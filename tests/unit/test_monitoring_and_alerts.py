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
) -> dict[str, str]:
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    payload = build_canonical_signing_payload(
        method=method,
        path=path,
        timestamp=ts,
        nonce=nonce,
        body=body,
    )
    sig = base64.b64encode(priv.sign(payload)).decode("ascii")
    return {
        "Content-Type": "application/json",
        "X-Device-ID": device_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
    }


def test_inventory_zabbix_metrics_alerts_and_tenant_isolation(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": superadmin_credentials["email"],
            "password": superadmin_credentials["password"],
        },
    )
    assert login.status_code == 200
    auth = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Create Tenant A and Tenant B
    t_a = client.post("/api/v1/tenants", headers=auth, json={"slug": "mon-tenant-a", "name": "Mon A"}).json()["id"]
    t_b = client.post("/api/v1/tenants", headers=auth, json={"slug": "mon-tenant-b", "name": "Mon B"}).json()["id"]

    # Enroll device in Tenant A
    tok = client.post(
        "/api/v1/enrollment-tokens",
        headers={**auth, "X-Tenant-ID": t_a},
        json={"name": "Mon Token", "max_uses": 1},
    ).json()["raw_token"]
    priv, pub_b64 = _gen_ed25519()
    enroll = client.post(
        "/api/v1/agent/enroll",
        json={
            "enrollment_token": tok,
            "hostname": "SRV-MON-01",
            "os_family": "windows",
            "os_version": "Windows Server 2022",
            "public_key_ed25519": pub_b64,
        },
    )
    assert enroll.status_code == 201
    device_id = enroll.json()["device_id"]

    # 1. Ingest hardware + software + services + processes + windows events inventory
    inv_body = json.dumps(
        {
            "hardware": {"cpu_cores": 8, "ram_total_mb": 32768, "disk_total_gb": 512},
            "software": [{"name": "PowerShell 7", "version": "7.4.6", "vendor": "Microsoft"}],
            "services": [{"name": "Zabbix Agent 2", "status": "running"}],
            "processes": [{"pid": 1234, "name": "endpoint-agent.exe", "cpu": 0.4}],
            "windows_events": [{"id": 1001, "level": "Warning", "source": "System"}],
        }
    ).encode("utf-8")
    inv_resp = client.post(
        "/api/v1/agent/inventory",
        content=inv_body,
        headers=_sign_headers(priv, device_id, "POST", "/api/v1/agent/inventory", inv_body),
    )
    assert inv_resp.status_code == 200, inv_resp.text
    assert inv_resp.json()["hardware"]["cpu_cores"] == 8

    # Query inventory in Tenant A -> OK; in Tenant B -> 404
    assert client.get(f"/api/v1/devices/{device_id}/inventory", headers={**auth, "X-Tenant-ID": t_a}).status_code == 200
    assert client.get(f"/api/v1/devices/{device_id}/inventory", headers={**auth, "X-Tenant-ID": t_b}).status_code == 404

    # 2. Ingest Zabbix Agent 2 critical CPU + Disk metrics -> triggers 2 critical alerts
    zbx_body = json.dumps(
        {
            "source": "zabbix_agent2",
            "zabbix_items": {
                "system.cpu.util": 95.4,
                "vm.memory.size[pused]": 68.0,
                "vfs.fs.size[C:,pused]": 93.2,
                "net.if.in[total]": 1024000,
                "net.if.out[total]": 512000,
                "proc.num[]": 142,
            },
        }
    ).encode("utf-8")
    m1 = client.post(
        "/api/v1/agent/metrics",
        content=zbx_body,
        headers=_sign_headers(priv, device_id, "POST", "/api/v1/agent/metrics", zbx_body),
    )
    assert m1.status_code == 200, m1.text
    assert m1.json()["alerts_triggered"] == 2

    # Verify metrics history & critical devices in Tenant A
    hist = client.get(f"/api/v1/devices/{device_id}/metrics", headers={**auth, "X-Tenant-ID": t_a})
    assert hist.status_code == 200
    assert hist.json()[0]["source"] == "zabbix_agent2"
    assert hist.json()[0]["cpu_percent"] == 95.4

    crit = client.get("/api/v1/monitoring/critical-devices", headers={**auth, "X-Tenant-ID": t_a})
    assert crit.status_code == 200
    assert len(crit.json()) == 1
    assert crit.json()[0]["open_alerts_count"] == 2

    # Tenant B sees 0 alerts and 0 critical devices
    assert client.get("/api/v1/alerts", headers={**auth, "X-Tenant-ID": t_b}).json()["items"] == []
    assert client.get("/api/v1/monitoring/critical-devices", headers={**auth, "X-Tenant-ID": t_b}).json() == []

    # 3. Acknowledge first alert and verify status
    alerts_a = client.get("/api/v1/alerts", headers={**auth, "X-Tenant-ID": t_a}).json()["items"]
    assert len(alerts_a) == 2
    ack = client.post(
        f"/api/v1/alerts/{alerts_a[0]['id']}/acknowledge",
        headers={**auth, "X-Tenant-ID": t_a},
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"

    # 4. Ingest normal metrics -> auto-resolves both alerts
    ok_body = json.dumps(
        {
            "source": "agent_native",
            "cpu_percent": 22.5,
            "ram_percent": 45.0,
            "disk_percent": 60.0,
            "process_count": 110,
        }
    ).encode("utf-8")
    m2 = client.post(
        "/api/v1/agent/metrics",
        content=ok_body,
        headers=_sign_headers(priv, device_id, "POST", "/api/v1/agent/metrics", ok_body),
    )
    assert m2.status_code == 200
    assert m2.json()["alerts_resolved"] == 2
