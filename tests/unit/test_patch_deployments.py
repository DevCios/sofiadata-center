"""Stage 6 S6.3: maintenance windows and Windows Update deployments."""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.automation.models import AutomationJobRun
from rmm_core.modules.devices.crypto import build_canonical_signing_payload
from rmm_core.modules.software.service import patch_target_state
from rmm_core.shared import patching

PASSWORD = "Patches!Password2026"  # noqa: S105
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
    client: TestClient, headers: dict[str, str], *, agent_version: str = "0.6.0", site_id: str | None = None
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
            "os_family": "windows",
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


def _outcome(reboot_status: str, reboot_required: bool = True) -> dict[str, Any]:
    return {
        "code": "ok",
        "updates": [{"kb": "KB5034441", "title": "2026-12 Cumulative Update", "result": "succeeded"}],
        "reboot_required": reboot_required,
        "reboot_status": reboot_status,
    }


# --- Maintenance window schedule -------------------------------------------------


def test_open_window_end_respects_timezone_days_and_midnight() -> None:
    # Saturdays 22:00 for 4 h in Lima (UTC-5): 2026-12-05 is a Saturday.
    window = patching.window_snapshot("America/Lima", [5], datetime.strptime("22:00", "%H:%M").time(), 240)
    sat_2330_lima = datetime(2026, 12, 6, 4, 30, tzinfo=timezone.utc)
    end = patching.open_window_end(window, sat_2330_lima)
    assert end is not None and end.astimezone(timezone.utc) == datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
    # Still open after midnight local time (Sunday 01:00), closed at 02:00.
    assert patching.open_window_end(window, datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)) is not None
    assert patching.open_window_end(window, datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)) is None
    # Same clock time on a Friday is outside the window.
    assert patching.open_window_end(window, datetime(2026, 12, 5, 4, 30, tzinfo=timezone.utc)) is None


def test_patch_target_state() -> None:
    def run(status: str, patch: dict[str, Any] | None) -> AutomationJobRun:
        return AutomationJobRun(status=status, stderr="", result={"patch": patch} if patch else {})

    assert patch_target_state(run("pending", None)).state == "pending"
    assert patch_target_state(run("succeeded", _outcome("scheduled"))).state == "verified"
    assert patch_target_state(run("succeeded", _outcome("not_required", reboot_required=False))).state == "verified"
    assert patch_target_state(run("succeeded", _outcome("postponed"))).state == "reboot_pending"
    assert patch_target_state(run("succeeded", {**_outcome("scheduled"), "code": "not_applicable", "updates": []})).state == "not_applicable"
    failed = {**_outcome("not_required"), "code": "partial", "updates": [{"kb": None, "title": "X", "result": "failed"}]}
    assert patch_target_state(run("succeeded", failed)).state == "failed"
    assert patch_target_state(run("failed", {**_outcome("not_required"), "code": "unavailable"})).detail.startswith("Windows Update")


# --- API flow ----------------------------------------------------------------------


def test_patch_deployment_by_site_window_approval_and_reboot(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "patch-a", "name": "Patch A"}).json()["id"]
    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "patch-b", "name": "Patch B"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "SA", "name": "Sede A"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "SB", "name": "Sede B"}).json()["id"]
    priv1, dev1 = _enroll(client, h, site_id=site_a)
    old_priv, old_dev = _enroll(client, h, site_id=site_a, agent_version="0.5.0")
    _, dev_b = _enroll(client, h, site_id=site_b)

    # Windows: validated time zone and duration; unique name per tenant.
    bad_tz = {"name": "Mala", "timezone": "Mars/Base", "days_of_week": [5], "start_time": "22:00", "duration_minutes": 240}
    assert client.post("/api/v1/software/maintenance-windows", headers=h, json=bad_tz).status_code == 422
    too_long = {**bad_tz, "timezone": "America/Lima", "duration_minutes": 1000}
    assert client.post("/api/v1/software/maintenance-windows", headers=h, json=too_long).status_code == 422
    win = client.post(
        "/api/v1/software/maintenance-windows",
        headers=h,
        json={"name": "Sábado noche", "timezone": "America/Lima", "days_of_week": [5], "start_time": "22:00", "duration_minutes": 240},
    )
    assert win.status_code == 201, win.text
    window_id = win.json()["id"]
    assert client.get("/api/v1/software/maintenance-windows", headers={**auth, "X-Tenant-ID": other}).json() == []

    # Request validation.
    def create(body: dict[str, Any]) -> Any:
        return client.post("/api/v1/software/patch-deployments", headers=h, json=body)

    base = {"name": "Parches diciembre", "classifications": ["Security Updates"], "site_id": site_a}
    assert create({**base, "classifications": []}).status_code == 422  # nothing selected
    assert create({**base, "kbs": ["5034441"]}).status_code == 422  # malformed KB
    assert create({**base, "classifications": ["Drivers"]}).status_code == 422  # out of scope
    assert create({**base, "reboot_policy": "if_required"}).status_code == 422  # reboot needs a window
    assert create({**base, "device_ids": [dev1]}).status_code == 422  # devices and site together

    created = create(
        {**base, "kbs": ["kb5034441"], "maintenance_window_id": window_id, "reboot_policy": "if_required"}
    )
    assert created.status_code == 201, created.text
    dep = created.json()
    assert dep["job_status"] == "awaiting_approval"
    assert dep["kbs"] == ["KB5034441"]
    assert dep["maintenance_window_name"] == "Sábado noche"
    assert dep["counts"]["pending"] == 2  # only site A devices

    # Two-person approval.
    assert client.post(f"/api/v1/automation/jobs/{dep['job_id']}/approve", headers=h).status_code == 403
    client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": "approver@patch-a.example.com", "full_name": "Aprobador", "password": PASSWORD,
              "role_code": "tenant_admin", "tenant_id": tenant},
    )
    approver = login("approver@patch-a.example.com", PASSWORD)
    assert client.post(f"/api/v1/automation/jobs/{dep['job_id']}/approve", headers=approver).json()["status"] == "queued"

    # Outside the window nothing is dispatched and the run stays pending.
    monkeypatch.setattr(patching, "open_window_end", lambda window, now: None)
    assert _poll(client, priv1, dev1) == []

    # Inside the window the signed action carries the reboot deadline (window end).
    window_end = datetime.now(timezone.utc) + timedelta(hours=2)
    monkeypatch.setattr(patching, "open_window_end", lambda window, now: window_end)
    polled = _poll(client, priv1, dev1)
    assert len(polled) == 1
    signed = json.loads(base64.b64decode(polled[0]["signed_payload"]))
    assert signed["kind"] == "patch"
    assert signed["patch"]["kbs"] == ["KB5034441"]
    assert signed["patch"]["classifications"] == ["Security Updates"]
    assert signed["patch"]["reboot_policy"] == "if_required"
    assert signed["patch"]["reboot_deadline"] == int(window_end.timestamp())
    assert "body" not in signed

    # An agent older than 0.6.0 never receives a patch job.
    assert _poll(client, old_priv, old_dev) == []

    # The user postponed the reboot: installed, but the device still needs a restart.
    ok = _report(client, priv1, dev1, polled[0]["run_id"], {"status": "succeeded", "exit_code": 0, "patch": _outcome("postponed")})
    assert ok.status_code == 200, ok.text
    detail = client.get(f"/api/v1/software/patch-deployments/{dep['id']}", headers=h).json()
    states = {t["device_id"]: t for t in detail["targets"]}
    assert states[dev1]["state"] == "reboot_pending"
    assert states[dev1]["updates"][0]["kb"] == "KB5034441"
    assert states[old_dev]["state"] == "failed" and "0.6.0" in states[old_dev]["detail"]
    assert dev_b not in states

    # A result without the patch outcome cannot verify anything.
    second = create({"name": "Definiciones", "classifications": ["Definition Updates"], "device_ids": [dev1]}).json()
    assert second["maintenance_window_id"] is None
    client.post(f"/api/v1/automation/jobs/{second['job_id']}/approve", headers=approver)
    run_id = _poll(client, priv1, dev1)[0]["run_id"]
    _report(client, priv1, dev1, run_id, {"status": "succeeded", "exit_code": 0})
    target = client.get(f"/api/v1/software/patch-deployments/{second['id']}", headers=h).json()["targets"][0]
    assert target["state"] == "failed"

    listed = client.get("/api/v1/software/patch-deployments", headers=h).json()
    assert listed["meta"]["total_items"] == 2
    assert client.get("/api/v1/software/patch-deployments", headers={**auth, "X-Tenant-ID": other}).json()["items"] == []
    assert client.delete(f"/api/v1/software/maintenance-windows/{window_id}", headers=h).status_code == 409


def test_patch_deployment_without_window_never_sends_a_reboot_deadline(
    client: TestClient, superadmin_credentials: dict[str, str], login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "patch-nw", "name": "Patch NW"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    priv, dev = _enroll(client, h)
    dep = client.post(
        "/api/v1/software/patch-deployments",
        headers=h,
        json={"name": "Sin ventana", "kbs": ["KB5034441"], "device_ids": [dev]},
    ).json()
    client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": "approver@patch-nw.example.com", "full_name": "Aprobador", "password": PASSWORD,
              "role_code": "tenant_admin", "tenant_id": tenant},
    )
    approver = login("approver@patch-nw.example.com", PASSWORD)
    client.post(f"/api/v1/automation/jobs/{dep['job_id']}/approve", headers=approver)
    signed = json.loads(base64.b64decode(_poll(client, priv, dev)[0]["signed_payload"]))
    assert signed["patch"]["reboot_policy"] == "never"
    assert signed["patch"]["reboot_deadline"] == 0
