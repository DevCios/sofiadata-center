"""Stage 7 S7.4: asset lifecycle, warranty notices and site scope (ADR-0011)."""

from __future__ import annotations

import base64
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.assets.models import Asset, AssetEvent
from rmm_core.modules.assets.service import warranty_state_for, warranty_sweep
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Assets!Password2026"  # noqa: S105
ASSETS = "/api/v1/assets"


def _setup(client: TestClient, login: Any, creds: dict[str, str], slug: str = "assets-a") -> dict[str, Any]:
    auth = login(creds["email"], creds["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": slug, "name": slug.upper()}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "LIM", "name": "Lima"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "CUS", "name": "Cusco"}).json()["id"]
    return {"auth": auth, "tenant": tenant, "h": h, "site_a": site_a, "site_b": site_b}


def _user(client: TestClient, auth: dict[str, str], tenant: str, email: str, role: str, **kw: Any) -> None:
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": email, "full_name": email.split("@")[0], "password": PASSWORD, "role_code": role,
              "tenant_id": tenant, **kw},
    )
    assert resp.status_code == 201, resp.text


def _enroll(client: TestClient, h: dict[str, str], site_id: str | None, hostname: str) -> str:
    token = client.post(
        "/api/v1/enrollment-tokens", headers=h, json={"name": "Token", "max_uses": 1, "site_id": site_id}
    ).json()["raw_token"]
    pub = base64.b64encode(
        Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    resp = client.post(
        "/api/v1/agent/enroll",
        json={"enrollment_token": token, "hostname": hostname, "os_family": "windows",
              "public_key_ed25519": pub, "agent_version": "0.7.0"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["device_id"])


def _asset(client: TestClient, h: dict[str, str], tag: str, **kw: Any) -> dict[str, Any]:
    resp = client.post(ASSETS, headers=h, json={"asset_tag": tag, "name": f"Activo {tag}", **kw})
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


def _status(client: TestClient, h: dict[str, str], asset_id: str, **body: Any) -> Any:
    return client.post(f"{ASSETS}/{asset_id}/status", headers=h, json=body)


def test_warranty_state_rules() -> None:
    today = date(2026, 12, 6)
    assert warranty_state_for("in_stock", None, today) == "none"
    assert warranty_state_for("assigned", today + timedelta(days=31), today) == "ok"
    assert warranty_state_for("assigned", today + timedelta(days=30), today) == "expiring"
    assert warranty_state_for("assigned", today, today) == "expiring"
    assert warranty_state_for("in_repair", today - timedelta(days=1), today) == "expired"
    assert warranty_state_for("retired", today - timedelta(days=1), today) == "none"


def test_lifecycle_links_and_history(client: TestClient, superadmin_credentials: dict[str, str], login: Any) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    device = _enroll(client, h, env["site_a"], "PC-LIMA-01")
    dept = client.post(
        f"/api/v1/sites/{env['site_a']}/departments", headers=h, json={"code": "CONT", "name": "Contabilidad"}
    ).json()["id"]

    # Linked to an enrolled device: the site comes from the device.
    candidates = client.get(f"{ASSETS}/link-candidates", headers=h).json()
    assert [(c["kind"], c["name"]) for c in candidates] == [("device", "PC-LIMA-01")]
    laptop = _asset(
        client, h, " LAP-001 ", category="laptop", device_id=device, department_id=dept, manufacturer="Dell",
        serial_number="SN123", purchase_date="2025-01-10", purchase_cost="1250.50", status="assigned",
        assignee_name="Ana Pérez", assignee_email="ana@cliente.pe",
    )
    assert (laptop["asset_tag"], laptop["site_name"], laptop["device_hostname"]) == ("LAP-001", "Lima", "PC-LIMA-01")
    assert (laptop["department_name"], laptop["status"], laptop["assignee_name"]) == ("Contabilidad", "assigned", "Ana Pérez")
    assert laptop["warranty_state"] == "none" and laptop["purchase_cost"] == "1250.50"
    assert [e["kind"] for e in laptop["events"]] == ["created"]
    assert client.get(f"{ASSETS}/link-candidates", headers=h).json() == []

    # Duplicates and invalid input.
    dup_tag = client.post(ASSETS, headers=h, json={"asset_tag": "LAP-001", "name": "Otro"})
    assert dup_tag.status_code == 400 and dup_tag.json()["error"]["code"] == "ASSET_TAG_EXISTS"
    dup_link = client.post(ASSETS, headers=h, json={"asset_tag": "LAP-002", "name": "Otro", "device_id": device})
    assert dup_link.status_code == 400 and dup_link.json()["error"]["code"] == "ASSET_LINK_EXISTS"
    no_assignee = client.post(ASSETS, headers=h, json={"asset_tag": "X", "name": "X", "status": "assigned"})
    assert no_assignee.status_code == 422
    bad_dates = client.post(
        ASSETS, headers=h,
        json={"asset_tag": "X", "name": "X", "purchase_date": "2026-01-01", "warranty_expires_on": "2025-01-01"},
    )
    assert bad_dates.status_code == 422
    wrong_dept = client.post(
        ASSETS, headers=h, json={"asset_tag": "X", "name": "X", "site_id": env["site_b"], "department_id": dept}
    )
    assert wrong_dept.json()["error"]["code"] == "ASSET_DEPARTMENT_SITE_MISMATCH"

    # Status flow: repair keeps the assignee, stock clears it, retired is final.
    lid = laptop["id"]
    repair = _status(client, h, lid, status="in_repair", note="Pantalla rota").json()
    assert (repair["status"], repair["assignee_name"]) == ("in_repair", "Ana Pérez")
    need = _status(client, h, lid, status="assigned")
    assert need.json()["error"]["code"] == "ASSET_ASSIGNEE_REQUIRED"
    back = _status(client, h, lid, status="assigned", assignee_name="Luis Rojas").json()
    assert back["assignee_name"] == "Luis Rojas" and back["assignee_email"] == ""
    same = _status(client, h, lid, status="assigned", assignee_name="Luis Rojas")
    assert same.json()["error"]["code"] == "ASSET_STATUS_UNCHANGED"
    stock = _status(client, h, lid, status="in_stock").json()
    assert (stock["status"], stock["assignee_name"]) == ("in_stock", "")
    retired = _status(client, h, lid, status="retired", note="Fin de vida").json()
    assert retired["retired_at"] is not None
    again = _status(client, h, lid, status="in_stock")
    assert again.json()["error"]["code"] == "ASSET_TRANSITION_INVALID"
    changes = [(e["data"]["from"], e["data"]["to"]) for e in reversed(retired["events"]) if e["kind"] == "status_changed"]
    assert changes == [
        ("assigned", "in_repair"), ("in_repair", "assigned"), ("assigned", "in_stock"), ("in_stock", "retired")
    ]

    # Edit: only real changes are recorded.
    body = {k: retired[k] for k in ("asset_tag", "name", "category", "manufacturer", "model", "serial_number",
                                     "site_id", "department_id", "device_id", "network_device_id", "supplier",
                                     "purchase_date", "purchase_cost", "warranty_expires_on", "notes")}
    unchanged = client.put(f"{ASSETS}/{lid}", headers=h, json=body).json()
    assert len(unchanged["events"]) == len(retired["events"])
    edited = client.put(f"{ASSETS}/{lid}", headers=h, json={**body, "notes": "Donado", "device_id": None}).json()
    assert edited["events"][0]["kind"] == "updated"
    assert edited["events"][0]["data"]["fields"] == ["device_id", "notes"]
    assert edited["device_id"] is None and edited["site_name"] == "Lima"

    # Filters and summary.
    _asset(client, h, "MON-001", category="monitor", site_id=env["site_b"])
    assert client.get(ASSETS, headers=h, params={"category": "monitor"}).json()["meta"]["total_items"] == 1
    assert client.get(ASSETS, headers=h, params={"q": "lap"}).json()["items"][0]["asset_tag"] == "LAP-001"
    s = client.get(f"{ASSETS}/summary", headers=h).json()
    assert s["total"] == 2 and s["by_status"] == {"in_stock": 1, "assigned": 0, "in_repair": 0, "retired": 1}

    # Deleting needs assets:manage and removes the history.
    assert client.delete(f"{ASSETS}/{lid}", headers=h).status_code == 204
    assert client.get(f"{ASSETS}/{lid}", headers=h).status_code == 404


def test_warranty_notices_and_sweep(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    today = datetime.now(timezone.utc).date()
    soon = _asset(client, h, "A-SOON", warranty_expires_on=(today + timedelta(days=10)).isoformat())
    later = _asset(client, h, "A-LATER", warranty_expires_on=(today + timedelta(days=45)).isoformat())
    gone = _asset(client, h, "A-GONE", warranty_expires_on=(today - timedelta(days=3)).isoformat())
    _asset(client, h, "A-NONE")

    # Creating with a close date records the notice at once.
    assert soon["warranty_state"] == "expiring" and soon["warranty_days_left"] == 10
    assert [e["kind"] for e in soon["events"]] == ["warranty_expiring", "created"]
    assert gone["warranty_state"] == "expired" and later["warranty_state"] == "ok"
    expiring = client.get(ASSETS, headers=h, params={"warranty": "expiring"}).json()["items"]
    assert [a["asset_tag"] for a in expiring] == ["A-SOON"]
    summary = client.get(f"{ASSETS}/summary", headers=h).json()
    assert (summary["warranty_expiring"], summary["warranty_expired"], summary["warranty_notice_days"]) == (1, 1, 30)

    # Days pass: the sweep moves states and records each notice once.
    def sweep(days: int) -> int:
        changed = warranty_sweep(db_session, datetime.now(timezone.utc) + timedelta(days=days))
        db_session.commit()
        return changed

    assert sweep(0) == 0
    assert sweep(20) == 2  # A-SOON expired, A-LATER expiring
    assert sweep(20) == 0
    db_session.expire_all()
    kinds = db_session.execute(
        select(AssetEvent.kind).join(Asset, Asset.id == AssetEvent.asset_id).where(Asset.asset_tag == "A-SOON")
        .order_by(AssetEvent.created_at)
    ).scalars().all()
    assert list(kinds).count("warranty_expired") == 1 and list(kinds).count("warranty_expiring") == 1

    # A retired asset gives no notices.
    _status(client, h, later["id"], status="retired")
    assert client.get(f"{ASSETS}/{later['id']}", headers=h).json()["warranty_state"] == "none"
    assert sweep(60) == 0


def test_site_scope_roles_and_isolation(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, auth, tenant = env["h"], env["auth"], env["tenant"]
    _user(client, auth, tenant, "tech@assets-a.example.com", "technician", allowed_site_ids=[env["site_b"]])
    _user(client, auth, tenant, "reader@assets-a.example.com", "read_only")
    lima = _asset(client, h, "LIM-1", site_id=env["site_a"])
    _asset(client, h, "CUS-1", site_id=env["site_b"])
    _asset(client, h, "STOCK-1")  # central stock, no site
    _enroll(client, h, env["site_a"], "PC-LIMA")
    _enroll(client, h, env["site_b"], "PC-CUSCO")

    tech = login("tech@assets-a.example.com", PASSWORD)
    assert [a["asset_tag"] for a in client.get(ASSETS, headers=tech).json()["items"]] == ["CUS-1"]
    assert client.get(f"{ASSETS}/summary", headers=tech).json()["total"] == 1
    assert [c["name"] for c in client.get(f"{ASSETS}/link-candidates", headers=tech).json()] == ["PC-CUSCO"]
    assert client.get(f"{ASSETS}/{lima['id']}", headers=tech).status_code == 404
    assert _status(client, tech, lima["id"], status="in_repair").status_code == 404
    assert client.post(ASSETS, headers=tech, json={"asset_tag": "T1", "name": "x"}).status_code == 403
    assert client.post(
        ASSETS, headers=tech, json={"asset_tag": "T1", "name": "x", "site_id": env["site_a"]}
    ).status_code == 403
    mine = client.post(ASSETS, headers=tech, json={"asset_tag": "T1", "name": "x", "site_id": env["site_b"]})
    assert mine.status_code == 201
    # Technicians write but cannot delete.
    assert client.delete(f"{ASSETS}/{mine.json()['id']}", headers=tech).status_code == 403

    reader = login("reader@assets-a.example.com", PASSWORD)
    assert client.get(ASSETS, headers=reader).json()["meta"]["total_items"] == 4
    assert client.post(ASSETS, headers=reader, json={"asset_tag": "R1", "name": "x"}).status_code == 403

    # Another tenant sees nothing and cannot reach the assets.
    other = _setup(client, login, superadmin_credentials, slug="assets-b")
    assert client.get(ASSETS, headers=other["h"]).json()["meta"]["total_items"] == 0
    assert client.get(f"{ASSETS}/{lima['id']}", headers=other["h"]).status_code == 404
    # The same tag is fine in another tenant.
    _asset(client, other["h"], "LIM-1")
    # A site of another tenant is rejected.
    cross = client.post(ASSETS, headers=other["h"], json={"asset_tag": "Z", "name": "x", "site_id": env["site_a"]})
    assert cross.status_code == 404
    assert uuid.UUID(lima["id"])
