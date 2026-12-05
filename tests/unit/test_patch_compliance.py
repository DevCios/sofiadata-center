"""Stage 6 S6.4: Windows Update compliance report."""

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
from rmm_core.modules.software.models import DevicePatchState
from rmm_core.modules.software.service import device_compliance

PATCHES = "/api/v1/agent/patches"
COMPLIANCE = "/api/v1/software/compliance"
PASSWORD = "Compliance!Password2026"  # noqa: S105
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

SECURITY = {"kb": "KB5034441", "title": "Cumulative", "classification": "Security Updates", "size_bytes": 1}
DEFINITIONS = {"title": "Defender definitions", "classification": "Definition Updates", "size_bytes": 1}


def _state(**kw: Any) -> DevicePatchState:
    base: dict[str, Any] = {
        "pending": [],
        "installed": [],
        "pending_count": 0,
        "reboot_required": False,
        "scanned_at": NOW - timedelta(hours=1),
        "last_error": None,
    }
    base.update(kw)
    return DevicePatchState(**base)


# --- Classification ------------------------------------------------------------


def test_device_compliance_rules() -> None:
    assert device_compliance(None, NOW).status == "unknown"
    assert device_compliance(_state(scanned_at=None, last_error="0x8024402C"), NOW).reasons[0].endswith("0x8024402C")

    # Only non-security updates pending: still compliant.
    assert device_compliance(_state(pending=[DEFINITIONS], pending_count=1), NOW).status == "compliant"

    blocked = device_compliance(_state(pending=[SECURITY, DEFINITIONS], pending_count=2), NOW)
    assert (blocked.status, blocked.blocking_count) == ("non_compliant", 1)

    reboot = device_compliance(_state(reboot_required=True), NOW)
    assert reboot.status == "non_compliant" and "Reinicio" in reboot.reasons[0]

    # An old scan cannot prove compliance, even if it was clean.
    assert device_compliance(_state(scanned_at=NOW - timedelta(days=8)), NOW).status == "stale"
    # Naive timestamps (SQLite) are read as UTC.
    assert device_compliance(_state(scanned_at=(NOW - timedelta(hours=1)).replace(tzinfo=None)), NOW).status == "compliant"


# --- API -----------------------------------------------------------------------


def _signed(priv: Ed25519PrivateKey, device_id: str, path: str, body: bytes) -> dict[str, str]:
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
    client: TestClient, headers: dict[str, str], hostname: str, *, site_id: str | None, os_family: str = "windows"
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
            "hostname": hostname,
            "os_family": os_family,
            "public_key_ed25519": pub,
            "agent_version": "0.6.0",
        },
    )
    assert resp.status_code == 201, resp.text
    return priv, resp.json()["device_id"]


def _report(client: TestClient, priv: Ed25519PrivateKey, device_id: str, pending: list[dict[str, Any]]) -> None:
    body = {
        "pending": pending,
        "installed": [],
        "reboot_required": False,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
    }
    raw = json.dumps(body).encode("utf-8")
    resp = client.post(PATCHES, content=raw, headers=_signed(priv, device_id, PATCHES, raw))
    assert resp.status_code == 200, resp.text


def test_compliance_report_by_site_and_tenant(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "comp-a", "name": "Comp A"}).json()["id"]
    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "comp-b", "name": "Comp B"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "CA", "name": "Central"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "CB", "name": "Norte"}).json()["id"]

    ok_priv, ok_dev = _enroll(client, h, "WIN-OK", site_id=site_a)
    bad_priv, bad_dev = _enroll(client, h, "WIN-BAD", site_id=site_a)
    _, silent_dev = _enroll(client, h, "WIN-SILENT", site_id=site_b)
    _enroll(client, h, "LNX-01", site_id=site_a, os_family="linux")  # out of scope: not Windows

    _report(client, ok_priv, ok_dev, [DEFINITIONS])
    _report(client, bad_priv, bad_dev, [SECURITY])

    resp = client.get(COMPLIANCE, headers=h)
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["total"] == 3
    assert report["counts"] == {"compliant": 1, "non_compliant": 1, "stale": 0, "unknown": 1}
    assert report["compliance_percent"] == 33.3
    by_host = {d["hostname"]: d for d in report["devices"]}
    assert by_host["WIN-OK"]["status"] == "compliant"
    assert by_host["WIN-BAD"]["status"] == "non_compliant" and by_host["WIN-BAD"]["blocking_count"] == 1
    assert by_host["WIN-SILENT"]["status"] == "unknown" and by_host["WIN-SILENT"]["device_id"] == silent_dev
    sites = {s["site_name"]: s for s in report["sites"]}
    assert sites["Central"]["total"] == 2 and sites["Norte"]["counts"]["unknown"] == 1

    # Site filter.
    only_b = client.get(COMPLIANCE, headers=h, params={"site_id": site_b}).json()
    assert [d["hostname"] for d in only_b["devices"]] == ["WIN-SILENT"]

    # A technician restricted to site A sees only its devices and cannot ask for site B.
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "tech@comp-a.example.com",
            "full_name": "Técnico",
            "password": PASSWORD,
            "role_code": "technician",
            "tenant_id": tenant,
            "allowed_site_ids": [site_a],
        },
    )
    assert resp.status_code == 201, resp.text
    tech = login("tech@comp-a.example.com", PASSWORD)
    scoped = client.get(COMPLIANCE, headers=tech).json()
    assert sorted(d["hostname"] for d in scoped["devices"]) == ["WIN-BAD", "WIN-OK"]
    assert client.get(COMPLIANCE, headers=tech, params={"site_id": site_b}).status_code == 403

    # Another tenant sees none of it; an empty fleet has no percentage.
    empty = client.get(COMPLIANCE, headers={**auth, "X-Tenant-ID": other}).json()
    assert empty["total"] == 0 and empty["compliance_percent"] is None

    # A revoked device leaves the report.
    assert client.post(f"/api/v1/devices/{bad_dev}/revoke", headers=h, json={"reason": "baja"}).status_code in (200, 204)
    assert client.get(COMPLIANCE, headers=h).json()["total"] == 2
