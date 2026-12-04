from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient


def _gen_pubkey() -> str:
    priv = Ed25519PrivateKey.generate()
    return base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")


def test_remote_access_policies_consent_unattended_revocation_and_isolation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    os.environ["MESHCENTRAL_BASE_URL"] = "https://remote.example.com"
    os.environ["MESHCENTRAL_SIGNING_KEY"] = "test-meshcentral-hmac-signing-key"
    try:
        login = client.post(
            "/api/v1/auth/login",
            json={
                "email": superadmin_credentials["email"],
                "password": superadmin_credentials["password"],
            },
        )
        assert login.status_code == 200
        auth = {"Authorization": f"Bearer {login.json()['access_token']}"}

        t_a = client.post("/api/v1/tenants", headers=auth, json={"slug": "rem-a", "name": "Rem A"}).json()["id"]
        t_b = client.post("/api/v1/tenants", headers=auth, json={"slug": "rem-b", "name": "Rem B"}).json()["id"]

        # Enroll device in Tenant A
        tok = client.post(
            "/api/v1/enrollment-tokens",
            headers={**auth, "X-Tenant-ID": t_a},
            json={"name": "Remote Token", "max_uses": 1},
        ).json()["raw_token"]
        dev_id = client.post(
            "/api/v1/agent/enroll",
            json={
                "enrollment_token": tok,
                "hostname": "WIN-REM-01",
                "os_family": "windows",
                "public_key_ed25519": _gen_pubkey(),
            },
        ).json()["device_id"]

        # 1. Default policy denies unattended access (403)
        unatt_denied = client.post(
            "/api/v1/remote-access/sessions",
            headers={**auth, "X-Tenant-ID": t_a},
            json={
                "device_id": dev_id,
                "mode": "desktop",
                "access_type": "unattended",
                "reason": "Mantenimiento nocturno",
            },
        )
        assert unatt_denied.status_code == 403

        # 2. Attended session starts in awaiting_consent without launch_url until approved
        s1 = client.post(
            "/api/v1/remote-access/sessions",
            headers={**auth, "X-Tenant-ID": t_a},
            json={
                "device_id": dev_id,
                "mode": "desktop",
                "access_type": "attended",
                "reason": "Soporte impresora usuario",
            },
        )
        assert s1.status_code == 201, s1.text
        assert s1.json()["status"] == "awaiting_consent"
        assert s1.json()["launch_url"] is None
        s1_id = s1.json()["id"]

        # 3. Approving consent activates session and returns signed MeshCentral launch_url
        approved = client.post(
            f"/api/v1/remote-access/sessions/{s1_id}/consent",
            headers={**auth, "X-Tenant-ID": t_a},
            json={"approved": True},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "active"
        assert approved.json()["launch_url"].startswith("https://remote.example.com/?")

        # 4. Cross-tenant isolation: Tenant B cannot see or revoke Tenant A's session
        assert client.get("/api/v1/remote-access/sessions", headers={**auth, "X-Tenant-ID": t_b}).json()["items"] == []
        assert (
            client.post(
                f"/api/v1/remote-access/sessions/{s1_id}/revoke",
                headers={**auth, "X-Tenant-ID": t_b},
            ).status_code
            == 404
        )

        # 5. Revoke active session in Tenant A -> clears launch_url & records audit
        rev = client.post(
            f"/api/v1/remote-access/sessions/{s1_id}/revoke",
            headers={**auth, "X-Tenant-ID": t_a},
        )
        assert rev.status_code == 200
        assert rev.json()["status"] == "revoked"
        assert rev.json()["launch_url"] is None

        # 6. Enable unattended policy -> unattended terminal session becomes immediately active
        pol = client.patch(
            "/api/v1/remote-access/policy",
            headers={**auth, "X-Tenant-ID": t_a},
            json={"allow_unattended_access": True, "max_session_minutes": 30},
        )
        assert pol.status_code == 200
        assert pol.json()["allow_unattended_access"] is True

        s2 = client.post(
            "/api/v1/remote-access/sessions",
            headers={**auth, "X-Tenant-ID": t_a},
            json={
                "device_id": dev_id,
                "mode": "terminal",
                "access_type": "unattended",
                "reason": "Diagnóstico servicio Windows",
            },
        )
        assert s2.status_code == 201
        assert s2.json()["status"] == "active"
        assert "viewmode=12" in s2.json()["launch_url"]

        # 7. Revoked device cannot start remote sessions (403)
        client.post(f"/api/v1/devices/{dev_id}/revoke", headers={**auth, "X-Tenant-ID": t_a})
        blocked = client.post(
            "/api/v1/remote-access/sessions",
            headers={**auth, "X-Tenant-ID": t_a},
            json={
                "device_id": dev_id,
                "mode": "files",
                "access_type": "attended",
                "reason": "Intento en equipo revocado",
            },
        )
        assert blocked.status_code == 403
    finally:
        os.environ.pop("MESHCENTRAL_BASE_URL", None)
        os.environ.pop("MESHCENTRAL_SIGNING_KEY", None)
