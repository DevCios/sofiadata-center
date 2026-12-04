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


def _sign(priv: Ed25519PrivateKey, device_id: str, path: str, body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    payload = build_canonical_signing_payload(method="POST", path=path, timestamp=ts, nonce=nonce, body=body)
    sig = base64.b64encode(priv.sign(payload)).decode("ascii")
    return {
        "Content-Type": "application/json",
        "X-Device-ID": device_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
    }


def test_automation_script_approval_dispatch_execution_cancel_and_isolation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    login = client.post(
        "/api/v1/auth/login",
        json={"email": superadmin_credentials["email"], "password": superadmin_credentials["password"]},
    )
    assert login.status_code == 200
    auth = {"Authorization": f"Bearer {login.json()['access_token']}"}

    t_a = client.post("/api/v1/tenants", headers=auth, json={"slug": "auto-a", "name": "Auto A"}).json()["id"]
    t_b = client.post("/api/v1/tenants", headers=auth, json={"slug": "auto-b", "name": "Auto B"}).json()["id"]

    tok = client.post(
        "/api/v1/enrollment-tokens",
        headers={**auth, "X-Tenant-ID": t_a},
        json={"name": "Auto Token", "max_uses": 1},
    ).json()["raw_token"]
    priv, pub_b64 = _gen_ed25519()
    dev_id = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": tok,
            "hostname": "WIN-AUTO-01",
            "os_family": "windows",
            "public_key_ed25519": pub_b64,
        },
    ).json()["device_id"]

    # 1. Create critical PowerShell 7 script with parameter schema (requires approval automatically)
    s_resp = client.post(
        "/api/v1/automation/scripts",
        headers={**auth, "X-Tenant-ID": t_a},
        json={
            "name": "Restart Spooler",
            "shell": "pwsh",
            "body": "Restart-Service -Name $env:RMM_PARAM_SERVICE_NAME",
            "parameters_schema": {"SERVICE_NAME": {"type": "string", "required": True}},
            "risk_level": "critical",
            "timeout_seconds": 60,
        },
    )
    assert s_resp.status_code == 201, s_resp.text
    script_id = s_resp.json()["id"]
    assert s_resp.json()["requires_approval"] is True
    assert len(s_resp.json()["sha256_hash"]) == 64

    # 2. Reject invalid parameter (not in schema)
    bad_param = client.post(
        "/api/v1/automation/jobs",
        headers={**auth, "X-Tenant-ID": t_a},
        json={
            "script_id": script_id,
            "name": "Bad Param Job",
            "device_ids": [dev_id],
            "parameters": {"UNEXPECTED": "x"},
        },
    )
    assert bad_param.status_code == 400

    # 3. Create valid critical job -> starts in awaiting_approval
    j_resp = client.post(
        "/api/v1/automation/jobs",
        headers={**auth, "X-Tenant-ID": t_a},
        json={
            "script_id": script_id,
            "name": "Restart Spooler Pilot",
            "device_ids": [dev_id],
            "parameters": {"SERVICE_NAME": "Spooler"},
        },
    )
    assert j_resp.status_code == 201, j_resp.text
    job_id = j_resp.json()["id"]
    assert j_resp.json()["status"] == "awaiting_approval"

    # 4. Agent poll BEFORE approval returns 0 jobs!
    poll_body = b"{}"
    p1 = client.post("/api/v1/agent/jobs/poll", content=poll_body, headers=_sign(priv, dev_id, "/api/v1/agent/jobs/poll", poll_body))
    assert p1.status_code == 200
    assert p1.json() == []

    # 5. Cross-tenant isolation: Tenant B cannot see or approve Tenant A's job
    assert client.get("/api/v1/automation/jobs", headers={**auth, "X-Tenant-ID": t_b}).json()["items"] == []
    assert client.post(f"/api/v1/automation/jobs/{job_id}/approve", headers={**auth, "X-Tenant-ID": t_b}).status_code == 404

    # 6. Approve job in Tenant A -> agent poll now receives job with SHA-256 hash
    app_resp = client.post(f"/api/v1/automation/jobs/{job_id}/approve", headers={**auth, "X-Tenant-ID": t_a})
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "queued"

    p2 = client.post("/api/v1/agent/jobs/poll", content=poll_body, headers=_sign(priv, dev_id, "/api/v1/agent/jobs/poll", poll_body))
    assert p2.status_code == 200
    assert len(p2.json()) == 1
    run_id = p2.json()[0]["run_id"]
    assert p2.json()[0]["sha256_hash"] == s_resp.json()["sha256_hash"]

    # 7. Agent reports execution result -> job transitions to completed
    res_body = json.dumps({"status": "succeeded", "exit_code": 0, "stdout": "Spooler restarted", "stderr": ""}).encode("utf-8")
    r_path = f"/api/v1/agent/jobs/{run_id}/result"
    r_resp = client.post(r_path, content=res_body, headers=_sign(priv, dev_id, r_path, res_body))
    assert r_resp.status_code == 200
    assert r_resp.json()["status"] == "succeeded"

    runs = client.get(f"/api/v1/automation/jobs/{job_id}/runs", headers={**auth, "X-Tenant-ID": t_a})
    assert runs.status_code == 200
    assert runs.json()[0]["stdout"] == "Spooler restarted"

    # 8. Create another job and cancel it before execution -> agent poll gets nothing
    j2 = client.post(
        "/api/v1/automation/jobs",
        headers={**auth, "X-Tenant-ID": t_a},
        json={
            "script_id": script_id,
            "name": "Cancelable Job",
            "device_ids": [dev_id],
            "parameters": {"SERVICE_NAME": "Spooler"},
        },
    ).json()["id"]
    c_resp = client.post(f"/api/v1/automation/jobs/{j2}/cancel", headers={**auth, "X-Tenant-ID": t_a})
    assert c_resp.status_code == 200
    assert c_resp.json()["status"] == "canceled"
