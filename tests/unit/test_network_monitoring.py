"""Stage 7 S7.1: network monitoring through an agent probe (ADR-0009)."""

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
from rmm_core.shared import netprobe

PASSWORD = "Network!Password2026"  # noqa: S105
COMMUNITY = "s3cr3t-community"
CONFIG = "/api/v1/agent/network/config"
SAMPLES = "/api/v1/agent/network/samples"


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


def _post(client: TestClient, priv: Ed25519PrivateKey, dev: str, path: str, body: dict[str, Any]) -> Any:
    raw = json.dumps(body).encode("utf-8")
    return client.post(path, content=raw, headers=_sign(priv, dev, path, raw))


def _enroll(
    client: TestClient, headers: dict[str, str], *, site_id: str | None, agent_version: str = "0.7.0"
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
            "hostname": f"PROBE-{uuid.uuid4().hex[:6]}",
            "os_family": "windows",
            "public_key_ed25519": pub,
            "agent_version": agent_version,
        },
    )
    assert resp.status_code == 201, resp.text
    return priv, resp.json()["device_id"]


def _sample(device_id: str, *, reachable: bool, snmp: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    return {
        "network_device_id": device_id,
        "collected_at": kw.get("at", datetime.now(timezone.utc)).isoformat(),
        "reachable": reachable,
        "latency_ms": 1.5 if reachable else None,
        "snmp": snmp,
    }


SNMP_OK = {
    "ok": True,
    "sys_name": "core-sw",
    "sys_descr": "Cisco IOS",
    "uptime_seconds": 86400,
    "interfaces": [
        {"index": 1, "name": "Gi0/1", "oper_status": "up", "admin_status": "up", "in_errors": 2},
        {"index": 2, "name": "Gi0/2", "oper_status": "down", "admin_status": "up"},
    ],
}


def test_address_and_version_rules() -> None:
    assert netprobe.normalize_address(" 192.168.1.10 ") == "192.168.1.10"
    assert netprobe.normalize_address("Printer-01.Office.local") == "printer-01.office.local"
    for bad in ("http://10.0.0.1", "10.0.0.1:161", "127.0.0.1", "224.0.0.1", "a b", "0.0.0.0"):  # noqa: S104
        try:
            netprobe.normalize_address(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} must be rejected")
    assert netprobe.version_at_least("0.7.0", "0.7.0")
    assert not netprobe.version_at_least("0.6.9", "0.7.0")
    assert not netprobe.version_at_least("garbage", "0.7.0")


def test_network_probe_flow_alerts_and_isolation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    login,  # type: ignore[no-untyped-def]
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "net-a", "name": "Net A"}).json()["id"]
    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "net-b", "name": "Net B"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "NA", "name": "Lima"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "NB", "name": "Cusco"}).json()["id"]

    # Credentials: validated, encrypted at rest and never returned.
    bad_v3 = {"name": "v3", "snmp_version": "v3", "username": "mon", "security_level": "authPriv",
              "auth_protocol": "SHA", "auth_password": "short"}
    assert client.post("/api/v1/network/credentials", headers=h, json=bad_v3).status_code == 422
    assert client.post(
        "/api/v1/network/credentials", headers=h, json={"name": "x", "snmp_version": "v2c"}
    ).status_code == 422
    cred = client.post(
        "/api/v1/network/credentials",
        headers=h,
        json={"name": "Lectura", "snmp_version": "v2c", "community": COMMUNITY},
    )
    assert cred.status_code == 201, cred.text
    assert COMMUNITY not in cred.text
    cred_id = cred.json()["id"]
    assert COMMUNITY not in client.get("/api/v1/network/credentials", headers=h).text

    # Probes: only enrolled, site-assigned agents >= 0.7.0.
    old_priv, old_dev = _enroll(client, h, site_id=site_a, agent_version="0.6.0")
    resp = client.post("/api/v1/network/probes", headers=h, json={"device_id": old_dev})
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "PROBE_AGENT_TOO_OLD"
    _, nosite_dev = _enroll(client, h, site_id=None)
    assert client.post("/api/v1/network/probes", headers=h, json={"device_id": nosite_dev}).status_code == 400
    priv, dev = _enroll(client, h, site_id=site_a)
    probe = client.post("/api/v1/network/probes", headers=h, json={"device_id": dev})
    assert probe.status_code == 201, probe.text
    probe_id = probe.json()["id"]
    assert probe.json()["supported"] is True

    # The heartbeat tells only the probe to fetch its network configuration.
    hb = {"hostname": "PROBE", "agent_version": "0.7.0", "uptime_seconds": 1}
    resp = _post(client, priv, dev, "/api/v1/agent/heartbeat", hb)
    assert resp.status_code == 200 and resp.json()["network_probe"] is True, resp.text
    resp = _post(client, old_priv, old_dev, "/api/v1/agent/heartbeat", {**hb, "agent_version": "0.6.0"})
    assert resp.status_code == 200 and resp.json()["network_probe"] is False, resp.text

    # Network devices: address validation, same-site probe, unique address.
    base = {"site_id": site_a, "name": "Core switch", "address": "10.0.0.2", "kind": "switch",
            "credential_id": cred_id, "probe_id": probe_id}
    assert client.post("/api/v1/network/devices", headers=h, json={**base, "address": "10.0.0.2:161"}).status_code == 422
    assert client.post("/api/v1/network/devices", headers=h, json={**base, "site_id": site_b}).status_code == 400
    switch = client.post("/api/v1/network/devices", headers=h, json=base)
    assert switch.status_code == 201, switch.text
    switch_id = switch.json()["id"]
    assert switch.json()["effective_status"] == "unknown"
    assert client.post("/api/v1/network/devices", headers=h, json=base).status_code == 409
    printer = client.post(
        "/api/v1/network/devices",
        headers=h,
        json={**base, "name": "Impresora", "address": "printer-1.lima.local", "kind": "printer"},
    ).json()
    # A device of site B without a probe.
    cusco = client.post(
        "/api/v1/network/devices",
        headers=h,
        json={"site_id": site_b, "name": "Router Cusco", "address": "10.1.0.1", "kind": "router"},
    ).json()
    assert cusco["effective_status"] == "no_probe"

    # Agent config: non-probes get nothing; the probe gets its targets with secrets.
    assert _post(client, old_priv, old_dev, CONFIG, {}).json()["enabled"] is False
    cfg = _post(client, priv, dev, CONFIG, {})
    assert cfg.status_code == 200, cfg.text
    body = cfg.json()
    assert body["enabled"] and body["changed"]
    targets = {t["id"]: t for t in body["targets"]}
    assert set(targets) == {switch_id, printer["id"]}
    assert targets[switch_id]["snmp"]["community"] == COMMUNITY
    again = _post(client, priv, dev, CONFIG, {"etag": body["etag"]}).json()
    assert again == {"enabled": True, "changed": False, "etag": body["etag"], "targets": [], "reason": ""}

    # Samples: state, history and alerts (down only after two consecutive failures).
    ok = _post(client, priv, dev, SAMPLES, {"samples": [_sample(switch_id, reachable=True, snmp=SNMP_OK)]})
    assert ok.json() == {"accepted": 1, "rejected": 0, "alerts_triggered": 0, "alerts_resolved": 0}
    detail = client.get(f"/api/v1/network/devices/{switch_id}", headers=h).json()
    assert detail["effective_status"] == "up" and detail["sys_name"] == "core-sw"
    assert len(detail["interfaces"]) == 2 and detail["availability_24h"] == 100.0

    first = _post(client, priv, dev, SAMPLES, {"samples": [_sample(switch_id, reachable=False)]}).json()
    assert first["alerts_triggered"] == 0
    second = _post(client, priv, dev, SAMPLES, {"samples": [_sample(switch_id, reachable=False)]}).json()
    assert second["alerts_triggered"] == 1
    alerts = client.get("/api/v1/alerts", headers=h).json()["items"]
    down = [a for a in alerts if a["network_device_id"] == switch_id]
    assert len(down) == 1 and down[0]["metric_name"] == "network_down" and down[0]["device_id"] is None
    back = _post(client, priv, dev, SAMPLES, {"samples": [_sample(switch_id, reachable=True, snmp=SNMP_OK)]})
    assert back.json()["alerts_resolved"] == 1

    toner = {**SNMP_OK, "interfaces": [], "supplies": [{"description": "Black toner", "level_percent": 4}]}
    low = _post(client, priv, dev, SAMPLES, {"samples": [_sample(printer["id"], reachable=True, snmp=toner)]})
    assert low.json()["alerts_triggered"] == 1
    supply = [a for a in client.get("/api/v1/alerts", headers=h).json()["items"] if a["metric_name"] == "supply_low"]
    assert supply[0]["severity"] == "critical"

    # Rejected: devices of other probes, stale or future timestamps.
    now = datetime.now(timezone.utc)
    rejected = _post(
        client,
        priv,
        dev,
        SAMPLES,
        {"samples": [
            _sample(cusco["id"], reachable=True),
            _sample(switch_id, reachable=True, at=now + timedelta(hours=1)),
            _sample(switch_id, reachable=True, at=now - timedelta(hours=2)),
        ]},
    ).json()
    assert rejected["accepted"] == 0 and rejected["rejected"] == 3
    assert _post(client, old_priv, old_dev, SAMPLES, {"samples": []}).status_code == 403

    # A technician of site B sees neither Lima's devices nor their alerts.
    client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": "tech@net-a.example.com", "full_name": "Técnico", "password": PASSWORD,
              "role_code": "technician", "tenant_id": tenant, "allowed_site_ids": [site_b]},
    )
    tech = login("tech@net-a.example.com", PASSWORD)
    assert [d["name"] for d in client.get("/api/v1/network/devices", headers=tech).json()] == ["Router Cusco"]
    assert client.get(f"/api/v1/network/devices/{switch_id}", headers=tech).status_code == 404
    tech_alerts = client.get("/api/v1/alerts", headers=tech).json()["items"]
    assert all(a["network_device_id"] != printer["id"] for a in tech_alerts)
    assert client.post(
        "/api/v1/network/devices", headers=tech, json={**base, "address": "10.0.0.9"}
    ).status_code == 403  # read-only role

    # Tenant isolation.
    other_h = {**auth, "X-Tenant-ID": other}
    assert client.get("/api/v1/network/devices", headers=other_h).json() == []
    assert client.get(f"/api/v1/network/devices/{switch_id}", headers=other_h).status_code == 404

    # Revoking the probe's device leaves its targets "no probe", never "down".
    assert client.post(f"/api/v1/devices/{dev}/revoke", headers=h, json={"reason": "baja"}).status_code in (200, 204)
    assert client.get(f"/api/v1/network/devices/{switch_id}", headers=h).json()["effective_status"] == "no_probe"

    # In-use guards and audit.
    assert client.delete(f"/api/v1/network/credentials/{cred_id}", headers=h).status_code == 409
    assert client.delete(f"/api/v1/network/probes/{probe_id}", headers=h).status_code == 409
    audit = client.get("/api/v1/audit-logs", headers=h, params={"page_size": 100}).json()["items"]
    actions = {a["action"] for a in audit}
    assert {"network.credential_created", "network.probe_created", "network.device_created"} <= actions
