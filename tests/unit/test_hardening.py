"""Regression tests for the high-severity review findings (site scope, client IP,
job result integrity, users shared across tenants and production secrets)."""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from pydantic import ValidationError
from rmm_core.config import Settings
from rmm_core.modules.automation.service import expire_stale_runs
from rmm_core.modules.devices.crypto import build_canonical_signing_payload
from rmm_core.modules.roles.models import Role
from rmm_core.modules.users.models import UserMembership
from rmm_core.shared.http import client_ip
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import Request


def _sign(priv: Ed25519PrivateKey, device_id: str, path: str, body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    payload = build_canonical_signing_payload(method="POST", path=path, timestamp=ts, nonce=nonce, body=body)
    return {
        "Content-Type": "application/json",
        "X-Device-ID": device_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": base64.b64encode(priv.sign(payload)).decode("ascii"),
    }


def _enroll(client: TestClient, headers: dict[str, str], site_id: str | None = None) -> tuple[Ed25519PrivateKey, str]:
    token = client.post(
        "/api/v1/enrollment-tokens", headers=headers, json={"name": "Token", "max_uses": 1, "site_id": site_id}
    ).json()["raw_token"]
    priv = Ed25519PrivateKey.generate()
    pub = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    resp = client.post(
        "/api/v1/agent/enroll",
        json={"enrollment_token": token, "hostname": f"HOST-{uuid.uuid4().hex[:6]}", "os_family": "windows",
              "public_key_ed25519": pub},
    )
    assert resp.status_code == 201, resp.text
    return priv, resp.json()["device_id"]


def _create_user(client: TestClient, auth: dict[str, str], tenant_id: str, email: str, role: str,
                 **extra: object) -> str:
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": email, "full_name": role, "password": "Hardening!Password2026", "role_code": role,
              "tenant_id": tenant_id, **extra},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def test_site_restricted_technician_cannot_reach_other_sites(
    client: TestClient, superadmin_credentials: dict[str, str], login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "scope-a", "name": "Scope A"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "SA", "name": "Sede A"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "SB", "name": "Sede B"}).json()["id"]
    _, dev_a = _enroll(client, h, site_a)
    _, dev_b = _enroll(client, h, site_b)

    _create_user(client, auth, tenant, "tech@scope.example.com", "technician", allowed_site_ids=[site_a])
    tech = login("tech@scope.example.com", "Hardening!Password2026")

    assert client.get(f"/api/v1/devices/{dev_b}/inventory", headers=tech).status_code == 404
    assert client.get(f"/api/v1/devices/{dev_b}/metrics", headers=tech).status_code == 404

    def remote(device_id: str) -> int:
        return client.post(
            "/api/v1/remote-access/sessions",
            headers=tech,
            json={"device_id": device_id, "mode": "desktop", "access_type": "attended", "reason": "Soporte"},
        ).status_code

    assert remote(dev_b) == 404
    assert remote(dev_a) == 201
    assert [s["device_id"] for s in client.get("/api/v1/remote-access/sessions", headers=tech).json()["items"]] == [
        dev_a
    ]

    script = client.post(
        "/api/v1/automation/scripts", headers=tech, json={"name": "Fecha", "shell": "pwsh", "body": "Get-Date"}
    ).json()["id"]
    job = client.post(
        "/api/v1/automation/jobs", headers=tech, json={"script_id": script, "name": "Otra sede", "device_ids": [dev_b]}
    )
    assert job.status_code == 400

    # The tenant-wide admin dispatches to site B; the technician must not see or touch that job.
    other = client.post(
        "/api/v1/automation/jobs", headers=h, json={"script_id": script, "name": "Sede B", "device_ids": [dev_b]}
    ).json()["id"]
    assert all(j["id"] != other for j in client.get("/api/v1/automation/jobs", headers=tech).json()["items"])
    assert client.post(f"/api/v1/automation/jobs/{other}/cancel", headers=tech).status_code == 404

    for site in (site_b, None):
        denied = client.post("/api/v1/enrollment-tokens", headers=tech, json={"name": "Token", "site_id": site})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "SITE_ACCESS_DENIED"


def _request(peer: str, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "headers": headers, "client": (peer, 40000)})


def test_client_ip_ignores_forged_forwarded_for() -> None:
    assert client_ip(_request("8.8.8.8", "1.2.3.4")) == "8.8.8.8"
    assert client_ip(_request("172.18.0.5", "1.2.3.4, 198.51.100.9")) == "198.51.100.9"
    assert client_ip(_request("172.18.0.5")) == "172.18.0.5"


def test_job_result_cannot_be_overwritten_and_stale_runs_expire(
    client: TestClient, superadmin_credentials: dict[str, str], login, db_session: Session,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "runs-a", "name": "Runs A"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    priv, dev = _enroll(client, h)
    script = client.post(
        "/api/v1/automation/scripts", headers=h, json={"name": "Fecha", "shell": "pwsh", "body": "Get-Date"}
    ).json()["id"]

    def dispatch(name: str) -> tuple[str, str]:
        job = client.post(
            "/api/v1/automation/jobs", headers=h, json={"script_id": script, "name": name, "device_ids": [dev]}
        ).json()
        assert job["status"] == "queued", job
        poll = "/api/v1/agent/jobs/poll"
        runs = client.post(poll, content=b"{}", headers=_sign(priv, dev, poll, b"{}")).json()
        assert len(runs) == 1
        return job["id"], runs[0]["run_id"]

    def report(run_id: str) -> int:
        path = f"/api/v1/agent/jobs/{run_id}/result"
        body = json.dumps({"status": "succeeded", "exit_code": 0, "stdout": "forged"}).encode()
        return client.post(path, content=body, headers=_sign(priv, dev, path, body)).status_code

    _, run1 = dispatch("Primero")
    assert report(run1) == 200
    assert report(run1) == 409

    job2, run2 = dispatch("Sin respuesta")
    assert expire_stale_runs(db_session, datetime.now(timezone.utc) + timedelta(days=1)) == 1
    db_session.commit()
    runs = client.get(f"/api/v1/automation/jobs/{job2}/runs", headers=h).json()
    assert runs[0]["status"] == "timed_out"
    assert report(run2) == 409


def test_tenant_admin_cannot_affect_user_shared_with_other_tenant(
    client: TestClient, superadmin_credentials: dict[str, str], login, db_session: Session,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    t_a = client.post("/api/v1/tenants", headers=auth, json={"slug": "share-a", "name": "Share A"}).json()["id"]
    t_b = client.post("/api/v1/tenants", headers=auth, json={"slug": "share-b", "name": "Share B"}).json()["id"]
    _create_user(client, auth, t_a, "admin@share-a.example.com", "tenant_admin")
    admin_a = login("admin@share-a.example.com", "Hardening!Password2026")
    shared = _create_user(client, auth, t_a, "shared@example.com", "read_only")
    local = _create_user(client, auth, t_a, "local@example.com", "read_only")

    role = db_session.execute(select(Role).where(Role.code == "read_only")).scalar_one()
    db_session.add(UserMembership(user_id=uuid.UUID(shared), tenant_id=uuid.UUID(t_b), role_id=role.id, status="active"))
    db_session.commit()

    off = client.patch(f"/api/v1/users/{shared}", headers=admin_a, json={"is_active": False})
    assert off.status_code == 200, off.text
    assert off.json()["is_active"] is True
    assert [m["status"] for m in off.json()["memberships"]] == ["suspended"]
    shared_h = login("shared@example.com", "Hardening!Password2026")
    assert client.get("/api/v1/sites", headers={**shared_h, "X-Tenant-ID": t_a}).status_code == 403
    assert client.get("/api/v1/sites", headers={**shared_h, "X-Tenant-ID": t_b}).status_code == 200

    rename = client.patch(f"/api/v1/users/{shared}", headers=admin_a, json={"full_name": "Otro nombre"})
    assert rename.json()["error"]["code"] == "SHARED_USER_IDENTITY"
    sessions = client.post(f"/api/v1/users/{shared}/revoke-sessions", headers=admin_a)
    assert sessions.json()["error"]["code"] == "SHARED_USER_SESSIONS"

    local_off = client.patch(f"/api/v1/users/{local}", headers=admin_a, json={"is_active": False})
    assert local_off.json()["is_active"] is False


def test_production_rejects_development_secrets() -> None:
    fernet = Fernet.generate_key().decode()
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(APP_ENV="production", JWT_SECRET_KEY="short", MFA_ENCRYPTION_KEY=fernet, COOKIE_SECURE=True,
                 _env_file=None)
    with pytest.raises(ValidationError, match="MFA_ENCRYPTION_KEY"):
        Settings(APP_ENV="production", JWT_SECRET_KEY="x" * 64, MFA_ENCRYPTION_KEY="", COOKIE_SECURE=True,
                 _env_file=None)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(APP_ENV="production", JWT_SECRET_KEY="x" * 64, MFA_ENCRYPTION_KEY=fernet, COOKIE_SECURE=False,
                 _env_file=None)
    with pytest.raises(ValidationError, match="NETWORK_CREDENTIALS_KEY"):
        Settings(APP_ENV="production", JWT_SECRET_KEY="x" * 64, MFA_ENCRYPTION_KEY=fernet, COOKIE_SECURE=True,
                 NETWORK_CREDENTIALS_KEY="", _env_file=None)
    ok = Settings(APP_ENV="production", JWT_SECRET_KEY="x" * 64, MFA_ENCRYPTION_KEY=fernet, COOKIE_SECURE=True,
                  NETWORK_CREDENTIALS_KEY=Fernet.generate_key().decode(), _env_file=None)
    assert ok.app_env == "production"
