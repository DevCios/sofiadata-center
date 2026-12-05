"""Stage 6 S6.2: WinGet catalog and deployments as typed, two-person approved jobs."""

from __future__ import annotations

import base64
import json
import time
import uuid
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.automation.models import AutomationJobRun
from rmm_core.modules.devices.crypto import build_canonical_signing_payload
from rmm_core.modules.software.service import target_state
from rmm_core.shared import job_signing

PASSWORD = "Software!Password2026"
POLL = "/api/v1/agent/jobs/poll"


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


def _enroll(
    client: TestClient,
    headers: dict[str, str],
    *,
    agent_version: str = "0.5.0",
    os_family: str = "windows",
    site_id: str | None = None,
) -> tuple[Ed25519PrivateKey, str]:
    token = client.post(
        "/api/v1/enrollment-tokens", headers=headers, json={"name": "Token", "max_uses": 1, "site_id": site_id}
    ).json()["raw_token"]
    priv = Ed25519PrivateKey.generate()
    pub = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    resp = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": token,
            "hostname": f"WIN-{uuid.uuid4().hex[:6]}",
            "os_family": os_family,
            "public_key_ed25519": pub,
            "agent_version": agent_version,
        },
    )
    assert resp.status_code == 201, resp.text
    return priv, resp.json()["device_id"]


def _poll(client: TestClient, priv: Ed25519PrivateKey, dev: str) -> list[dict[str, Any]]:
    resp = client.post(POLL, content=b"{}", headers=_sign(priv, dev, POLL, b"{}"))
    assert resp.status_code == 200, resp.text
    return resp.json()


def _report(client: TestClient, priv: Ed25519PrivateKey, dev: str, run_id: str, body: dict[str, Any]) -> Any:
    path = f"/api/v1/agent/jobs/{run_id}/result"
    raw = json.dumps(body).encode("utf-8")
    return client.post(path, content=raw, headers=_sign(priv, dev, path, raw))


def _user(client: TestClient, auth: dict[str, str], login: Any, tenant: str, email: str, role: str, **extra: Any):  # type: ignore[no-untyped-def]
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": email, "full_name": role, "password": PASSWORD, "role_code": role, "tenant_id": tenant, **extra},
    )
    assert resp.status_code == 201, resp.text
    return login(email, PASSWORD)


def test_software_deployment_approval_dispatch_and_verification(
    client: TestClient, superadmin_credentials: dict[str, str], login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "sw-a", "name": "SW A"}).json()["id"]
    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "sw-b", "name": "SW B"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}

    priv, dev = _enroll(client, h)
    old_priv, old_dev = _enroll(client, h, agent_version="0.4.0")
    _, linux_dev = _enroll(client, h, os_family="linux")

    # Catalog: package ids are validated and unique per tenant (case-insensitive).
    bad = client.post("/api/v1/software/catalog", headers=h, json={"package_id": "x; rm -rf /", "display_name": "Bad"})
    assert bad.status_code == 422
    item = client.post(
        "/api/v1/software/catalog",
        headers=h,
        json={"package_id": "Mozilla.Firefox", "display_name": "Firefox", "pinned_version": "128.0"},
    )
    assert item.status_code == 201, item.text
    item_id = item.json()["id"]
    dup = client.post("/api/v1/software/catalog", headers=h, json={"package_id": "mozilla.firefox", "display_name": "FF"})
    assert dup.status_code == 409
    assert client.get("/api/v1/software/catalog", headers={**auth, "X-Tenant-ID": other}).json()["items"] == []

    # WinGet only exists on Windows.
    linux = client.post(
        "/api/v1/software/deployments",
        headers=h,
        json={"catalog_item_id": item_id, "operation": "install", "device_ids": [linux_dev]},
    )
    assert linux.status_code == 400
    assert linux.json()["error"]["code"] == "UNSUPPORTED_TARGET_OS"

    created = client.post(
        "/api/v1/software/deployments",
        headers=h,
        json={"catalog_item_id": item_id, "operation": "install", "device_ids": [dev, old_dev]},
    )
    assert created.status_code == 201, created.text
    deployment = created.json()
    assert deployment["job_status"] == "awaiting_approval"
    assert deployment["version"] == "128.0"
    assert deployment["counts"]["pending"] == 2

    # Never reaches the agent before approval; nobody approves their own deployment.
    assert _poll(client, priv, dev) == []
    job_id = deployment["job_id"]
    own = client.post(f"/api/v1/automation/jobs/{job_id}/approve", headers=h)
    assert own.status_code == 403
    approver = _user(client, auth, login, tenant, "approver@sw-a.example.com", "tenant_admin")
    assert client.post(f"/api/v1/automation/jobs/{job_id}/approve", headers=approver).json()["status"] == "queued"

    # The agent receives a signed typed action without any script body.
    polled = _poll(client, priv, dev)
    assert len(polled) == 1
    signed = base64.b64decode(polled[0]["signed_payload"])
    public_key = job_signing.public_key_b64()
    assert public_key is not None
    Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(
        base64.b64decode(polled[0]["signature"]), signed
    )
    payload = json.loads(signed)
    assert payload["kind"] == "software"
    assert payload["software"] == {"operation": "install", "package_id": "Mozilla.Firefox", "version": "128.0"}
    assert "body" not in payload and "sha256_hash" not in payload

    # An agent too old for typed actions never receives one: its run fails closed.
    assert _poll(client, old_priv, old_dev) == []

    outcome = {
        "operation": "install",
        "package_id": "Mozilla.Firefox",
        "code": "ok",
        "winget_exit_code": 0,
        "installed": True,
        "installed_version": "128.0",
    }
    ok = _report(
        client, priv, dev, polled[0]["run_id"],
        {"status": "succeeded", "exit_code": 0, "stdout": "Successfully installed", "software": outcome},
    )
    assert ok.status_code == 200, ok.text

    detail = client.get(f"/api/v1/software/deployments/{deployment['id']}", headers=h).json()
    states = {t["device_id"]: t for t in detail["targets"]}
    assert states[dev]["state"] == "verified"
    assert states[dev]["installed_version"] == "128.0"
    assert states[old_dev]["state"] == "failed"
    assert "0.5.0" in states[old_dev]["detail"]
    assert detail["counts"]["verified"] == 1 and detail["counts"]["failed"] == 1
    assert detail["job_status"] == "completed_with_errors"

    # A result that does not describe the dispatched action cannot verify it.
    second = client.post(
        "/api/v1/software/deployments",
        headers=h,
        json={"catalog_item_id": item_id, "operation": "uninstall", "device_ids": [dev]},
    ).json()
    assert second["version"] is None
    client.post(f"/api/v1/automation/jobs/{second['job_id']}/approve", headers=approver)
    run_id = _poll(client, priv, dev)[0]["run_id"]
    wrong = {**outcome, "operation": "uninstall", "package_id": "Other.Package", "installed": False}
    _report(client, priv, dev, run_id, {"status": "succeeded", "exit_code": 0, "software": wrong})
    target = client.get(f"/api/v1/software/deployments/{second['id']}", headers=h).json()["targets"][0]
    assert target["state"] == "failed"

    # Deployments are listed, tenant-isolated, and keep their catalog item alive.
    listed = client.get("/api/v1/software/deployments", headers=h).json()
    assert listed["meta"]["total_items"] == 2
    assert client.get("/api/v1/software/deployments", headers={**auth, "X-Tenant-ID": other}).json()["items"] == []
    assert client.get(f"/api/v1/software/deployments/{deployment['id']}", headers={**auth, "X-Tenant-ID": other}).status_code == 404
    assert client.delete(f"/api/v1/software/catalog/{item_id}", headers=h).status_code == 409


def test_site_restricted_user_sees_only_deployments_in_their_sites(
    client: TestClient, superadmin_credentials: dict[str, str], login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "sw-site", "name": "SW Site"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "SA", "name": "Sede A"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "SB", "name": "Sede B"}).json()["id"]
    _, dev_a = _enroll(client, h, site_id=site_a)
    _, dev_b = _enroll(client, h, site_id=site_b)
    item_id = client.post(
        "/api/v1/software/catalog", headers=h, json={"package_id": "7zip.7zip", "display_name": "7-Zip"}
    ).json()["id"]

    def deploy(device: str) -> dict[str, Any]:
        resp = client.post(
            "/api/v1/software/deployments",
            headers=h,
            json={"catalog_item_id": item_id, "operation": "install", "device_ids": [device]},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    in_a, in_b = deploy(dev_a), deploy(dev_b)
    tech = _user(client, auth, login, tenant, "tech@sw-site.example.com", "technician", allowed_site_ids=[site_a])

    listed = client.get("/api/v1/software/deployments", headers=tech).json()
    assert [d["id"] for d in listed["items"]] == [in_a["id"]]
    assert client.get(f"/api/v1/software/deployments/{in_b['id']}", headers=tech).status_code == 404
    # Regression: a job fully inside the user's sites used to recurse forever.
    assert client.get(f"/api/v1/automation/jobs/{in_a['job_id']}/runs", headers=tech).status_code == 200
    assert client.get(f"/api/v1/automation/jobs/{in_b['job_id']}/runs", headers=tech).status_code == 404
    denied = client.post(
        "/api/v1/software/deployments",
        headers=tech,
        json={"catalog_item_id": item_id, "operation": "install", "device_ids": [dev_b]},
    )
    assert denied.status_code == 400


def _run(status: str, software: dict[str, Any] | None = None, stderr: str = "") -> AutomationJobRun:
    return AutomationJobRun(status=status, stderr=stderr, result={"software": software} if software else {})


def test_target_state_requires_the_post_action_check() -> None:
    base = {"operation": "install", "package_id": "A.B", "code": "ok"}
    assert target_state(_run("pending"), "install", None).state == "pending"
    assert target_state(_run("timed_out"), "install", None).state == "failed"
    assert target_state(_run("failed", {**base, "code": "winget_unavailable"}), "install", None).detail.startswith("WinGet no")
    # Exit code 0 but the check could not run: succeeded, not verified.
    assert target_state(_run("succeeded", {**base, "installed": None}), "install", None).state == "succeeded"
    assert target_state(_run("succeeded", {**base, "installed": False}), "install", None).state == "failed"
    assert target_state(_run("succeeded", {**base, "installed": True}), "install", None).state == "verified"
    # Pinned version must match; unknown version is not conclusive.
    assert target_state(_run("succeeded", {**base, "installed": True, "installed_version": "1.0"}), "install", "2.0").state == "failed"
    assert target_state(_run("succeeded", {**base, "installed": True}), "install", "2.0").state == "succeeded"
    uninstall = {**base, "operation": "uninstall", "installed": False, "code": "not_applicable"}
    assert target_state(_run("succeeded", uninstall), "uninstall", None).state == "not_applicable"
