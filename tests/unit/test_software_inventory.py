"""Etapa 6 / S6.1: software inventory validation and Windows Update state."""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.devices.crypto import build_canonical_signing_payload


def _gen_ed25519() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, base64.b64encode(pub_raw).decode("ascii")


def _post_signed(
    client: TestClient, priv: Ed25519PrivateKey, device_id: str, path: str, payload: Any
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    signed = build_canonical_signing_payload(method="POST", path=path, timestamp=ts, nonce=nonce, body=body)
    headers = {
        "Content-Type": "application/json",
        "X-Device-ID": device_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": base64.b64encode(priv.sign(signed)).decode("ascii"),
    }
    return client.post(path, content=body, headers=headers)


def _enroll(client: TestClient, auth: dict[str, str], tenant_id: str, hostname: str) -> tuple[Ed25519PrivateKey, str]:
    token = client.post(
        "/api/v1/enrollment-tokens",
        headers={**auth, "X-Tenant-ID": tenant_id},
        json={"name": f"tok-{hostname}", "max_uses": 1},
    ).json()["raw_token"]
    priv, pub_b64 = _gen_ed25519()
    resp = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": token,
            "hostname": hostname,
            "os_family": "windows",
            "os_version": "Windows 11",
            "public_key_ed25519": pub_b64,
        },
    )
    assert resp.status_code == 201, resp.text
    return priv, resp.json()["device_id"]


def _setup(client: TestClient, login, creds: dict[str, str]):  # type: ignore[no-untyped-def]
    auth = login(creds["email"], creds["password"])
    t_a = client.post("/api/v1/tenants", headers=auth, json={"slug": "sw-a", "name": "SW A"}).json()["id"]
    t_b = client.post("/api/v1/tenants", headers=auth, json={"slug": "sw-b", "name": "SW B"}).json()["id"]
    priv, device_id = _enroll(client, auth, t_a, "PC-SW-01")
    return auth, t_a, t_b, priv, device_id


def _inventory(software: list[dict[str, Any]]) -> dict[str, Any]:
    return {"hardware": {"hostname": "PC-SW-01"}, "software": software}


def test_software_inventory_is_validated_and_stored(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
) -> None:
    auth, t_a, _, priv, device_id = _setup(client, login, superadmin_credentials)
    item = {
        "name": "7-Zip 24.08 (x64)",
        "version": "24.08",
        "publisher": "Igor Pavlov",
        "install_date": "2026-01-15",
        "architecture": "x64",
    }
    ok = _post_signed(client, priv, device_id, "/api/v1/agent/inventory", _inventory([item]))
    assert ok.status_code == 200, ok.text

    inv = client.get(f"/api/v1/devices/{device_id}/inventory", headers={**auth, "X-Tenant-ID": t_a})
    assert inv.status_code == 200
    assert inv.json()["software"] == [item]

    # Unknown fields, malformed dates and oversized lists are rejected
    for bad in (
        [{**item, "uninstall_string": "C:\\evil.exe"}],
        [{**item, "install_date": "15/01/2026"}],
        [{**item, "architecture": "sparc"}],
        [{"name": "app", "version": "1"}] * 5001,
    ):
        resp = _post_signed(client, priv, device_id, "/api/v1/agent/inventory", _inventory(bad))
        assert resp.status_code == 400, resp.text
        assert resp.json()["error"]["code"] == "INVALID_INVENTORY_PAYLOAD"


def test_patch_report_lifecycle_and_tenant_isolation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
) -> None:
    auth, t_a, t_b, priv, device_id = _setup(client, login, superadmin_credentials)
    headers_a = {**auth, "X-Tenant-ID": t_a}

    # Nothing reported yet
    assert client.get(f"/api/v1/devices/{device_id}/patches", headers=headers_a).status_code == 404

    report = {
        "pending": [
            {
                "kb": "KB5034441",
                "title": "2026-11 Cumulative Update",
                "classification": "Security Updates",
                "severity": "Critical",
                "size_bytes": 1024,
                "is_downloaded": False,
                "reboot_required": True,
            },
            {"title": "Defender definitions", "size_bytes": 10},
        ],
        "installed": [{"kb": "KB5031356", "description": "Update", "installed_on": "2026-11-20"}],
        "reboot_required": False,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
    }
    resp = _post_signed(client, priv, device_id, "/api/v1/agent/patches", report)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["pending_count"] == 2
    assert body["reboot_required"] is True  # derived from the pending update
    assert body["last_error"] is None

    # Tenant isolation: another tenant cannot read it
    assert client.get(f"/api/v1/devices/{device_id}/patches", headers={**auth, "X-Tenant-ID": t_b}).status_code == 404

    # A failed scan keeps the last good result and records the error
    failed = {"pending": [], "installed": [], "scan_error": "0x8024402C network error"}
    resp = _post_signed(client, priv, device_id, "/api/v1/agent/patches", failed)
    assert resp.status_code == 200, resp.text
    state = client.get(f"/api/v1/devices/{device_id}/patches", headers=headers_a).json()
    assert state["pending_count"] == 2
    assert state["last_error"] == "0x8024402C network error"

    # A scan time in the far future is replaced by the server time
    future = {**report, "scanned_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()}
    resp = _post_signed(client, priv, device_id, "/api/v1/agent/patches", future)
    scanned_at = datetime.fromisoformat(resp.json()["scanned_at"].replace("Z", "+00:00"))
    if scanned_at.tzinfo is None:  # SQLite drops the offset; PostgreSQL keeps it
        scanned_at = scanned_at.replace(tzinfo=timezone.utc)
    assert scanned_at < datetime.now(timezone.utc) + timedelta(minutes=1)
    assert resp.json()["last_error"] is None


def test_patch_report_rejects_malformed_entries(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
) -> None:
    _, _, _, priv, device_id = _setup(client, login, superadmin_credentials)
    for bad in (
        {"pending": [{"kb": "KB1; DROP", "title": "x"}]},
        {"pending": [{"title": ""}]},
        {"installed": [{"kb": "bad kb!"}]},
        {"pending": [], "unexpected": True},
        {"pending": [{"title": "x"}] * 1001},
    ):
        resp = _post_signed(client, priv, device_id, "/api/v1/agent/patches", bad)
        assert resp.status_code == 400, resp.text
        assert resp.json()["error"]["code"] == "INVALID_PATCH_REPORT"
