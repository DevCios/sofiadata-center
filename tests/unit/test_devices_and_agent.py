from __future__ import annotations

import base64
import json
import time
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from rmm_core.modules.devices.crypto import build_canonical_signing_payload


def _gen_ed25519() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, base64.b64encode(pub_raw).decode("ascii")


def _sign_headers(
    priv: Ed25519PrivateKey,
    device_id: str,
    method: str,
    path: str,
    body: bytes,
    nonce: str | None = None,
) -> dict[str, str]:
    ts = str(int(time.time()))
    n = nonce or uuid.uuid4().hex
    payload = build_canonical_signing_payload(
        method=method,
        path=path,
        timestamp=ts,
        nonce=n,
        body=body,
    )
    sig = base64.b64encode(priv.sign(payload)).decode("ascii")
    return {
        "Content-Type": "application/json",
        "X-Device-ID": device_id,
        "X-Timestamp": ts,
        "X-Nonce": n,
        "X-Signature": sig,
    }


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    assert token
    return str(token)


def test_agent_enrollment_heartbeat_replay_and_revocation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    admin_token = _login(client, superadmin_credentials["email"], superadmin_credentials["password"])
    auth_headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Create Tenant A & Tenant B
    t_a = client.post(
        "/api/v1/tenants",
        headers=auth_headers,
        json={"slug": "agent-tenant-a", "name": "Agent Tenant A"},
    )
    assert t_a.status_code == 201, t_a.text
    tenant_a_id = t_a.json()["id"]

    t_b = client.post(
        "/api/v1/tenants",
        headers=auth_headers,
        json={"slug": "agent-tenant-b", "name": "Agent Tenant B"},
    )
    assert t_b.status_code == 201, t_b.text
    tenant_b_id = t_b.json()["id"]

    # 2. Reject invalid enrollment token
    priv_key, pub_b64 = _gen_ed25519()
    bad_enroll = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": "enr_invalid_token_1234567890",
            "hostname": "WIN-ROGUE-01",
            "os_family": "windows",
            "os_version": "Windows 11 Pro 24H2",
            "arch": "amd64",
            "agent_version": "0.1.0",
            "public_key_ed25519": pub_b64,
        },
    )
    assert bad_enroll.status_code == 401

    # 3. Issue single-use enrollment token for Tenant A
    tok_resp = client.post(
        "/api/v1/enrollment-tokens",
        headers={**auth_headers, "X-Tenant-ID": tenant_a_id},
        json={"name": "Pilot Windows Token", "max_uses": 1, "expires_in_hours": 12},
    )
    assert tok_resp.status_code == 201, tok_resp.text
    raw_token = tok_resp.json()["raw_token"]
    assert raw_token.startswith("enr_")

    # 4. Enroll device with valid token
    enroll_resp = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": raw_token,
            "hostname": "WIN-PILOT-01",
            "os_family": "windows",
            "os_version": "Windows 11 Pro 24H2",
            "arch": "amd64",
            "agent_version": "0.1.0",
            "public_key_ed25519": pub_b64,
        },
    )
    assert enroll_resp.status_code == 201, enroll_resp.text
    device_id = enroll_resp.json()["device_id"]
    assert enroll_resp.json()["tenant_id"] == tenant_a_id

    # 5. Token exhausted (max_uses=1) -> second enrollment rejected
    _, pub_b64_2 = _gen_ed25519()
    exhausted_resp = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": raw_token,
            "hostname": "WIN-PILOT-02",
            "os_family": "windows",
            "public_key_ed25519": pub_b64_2,
        },
    )
    assert exhausted_resp.status_code == 401

    # 6. Signed heartbeat succeeds & updates supervisor status
    hb_body = json.dumps(
        {
            "hostname": "WIN-PILOT-01",
            "os_version": "Windows 11 Pro 24H2",
            "agent_version": "0.1.0",
            "uptime_seconds": 3600,
            "components": [
                {"name": "meshagent", "installed": False, "running": False},
                {"name": "zabbix-agent2", "installed": False, "running": False},
            ],
        }
    ).encode("utf-8")
    fixed_nonce = uuid.uuid4().hex
    hb_headers = _sign_headers(
        priv_key, device_id, "POST", "/api/v1/agent/heartbeat", hb_body, nonce=fixed_nonce
    )
    hb_resp = client.post("/api/v1/agent/heartbeat", content=hb_body, headers=hb_headers)
    assert hb_resp.status_code == 200, hb_resp.text
    assert hb_resp.json()["status"] == "ok"

    # 7. Replay with same nonce is rejected (401)
    replay_resp = client.post("/api/v1/agent/heartbeat", content=hb_body, headers=hb_headers)
    assert replay_resp.status_code == 401

    # 8. Tampered signature is rejected (401)
    bad_headers = _sign_headers(priv_key, device_id, "POST", "/api/v1/agent/heartbeat", hb_body)
    bad_headers["X-Signature"] = base64.b64encode(b"\x00" * 64).decode("ascii")
    tampered_resp = client.post("/api/v1/agent/heartbeat", content=hb_body, headers=bad_headers)
    assert tampered_resp.status_code == 401

    # 9. Cross-tenant isolation: Tenant B cannot see Tenant A's device
    list_a = client.get("/api/v1/devices", headers={**auth_headers, "X-Tenant-ID": tenant_a_id})
    assert list_a.status_code == 200
    assert any(d["id"] == device_id and d["status"] == "online" for d in list_a.json()["items"])

    list_b = client.get("/api/v1/devices", headers={**auth_headers, "X-Tenant-ID": tenant_b_id})
    assert list_b.status_code == 200
    assert all(d["id"] != device_id for d in list_b.json()["items"])

    # 10. Revoke device -> subsequent valid signed heartbeat rejected (401)
    rev_resp = client.post(
        f"/api/v1/devices/{device_id}/revoke",
        headers={**auth_headers, "X-Tenant-ID": tenant_a_id},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "revoked"

    post_revoke_headers = _sign_headers(priv_key, device_id, "POST", "/api/v1/agent/heartbeat", hb_body)
    post_revoke_hb = client.post("/api/v1/agent/heartbeat", content=hb_body, headers=post_revoke_headers)
    assert post_revoke_hb.status_code == 401
