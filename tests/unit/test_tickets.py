"""Stage 7 S7.2: Service Desk — tickets, SLA with business calendar, escalation."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.monitoring.models import Alert
from rmm_core.modules.tickets.models import Ticket, TicketEvent
from rmm_core.modules.tickets.service import auto_tickets_for_alerts, sla_sweep, utc
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Tickets!Password2026"  # noqa: S105
TICKETS = "/api/v1/tickets"
SETTINGS = "/api/v1/service-desk/settings"

TARGETS = {
    "critical": {"response_minutes": 30, "resolution_minutes": 240, "calendar": "24x7"},
    "high": {"response_minutes": 60, "resolution_minutes": 480, "calendar": "business"},
    "medium": {"response_minutes": 240, "resolution_minutes": 1440, "calendar": "business"},
    "low": {"response_minutes": 480, "resolution_minutes": 2400, "calendar": "business"},
}


def _setup(client: TestClient, login: Any, creds: dict[str, str], slug: str = "desk-a") -> dict[str, Any]:
    auth = login(creds["email"], creds["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": slug, "name": slug.upper()}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "LIM", "name": "Lima"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "CUS", "name": "Cusco"}).json()["id"]
    return {"auth": auth, "tenant": tenant, "h": h, "site_a": site_a, "site_b": site_b}


def _user(client: TestClient, auth: dict[str, str], tenant: str, email: str, role: str, **kw: Any) -> str:
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": email, "full_name": email.split("@")[0], "password": PASSWORD, "role_code": role,
              "tenant_id": tenant, **kw},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def _enroll(client: TestClient, h: dict[str, str], site_id: str | None) -> str:
    token = client.post(
        "/api/v1/enrollment-tokens", headers=h, json={"name": "Token", "max_uses": 1, "site_id": site_id}
    ).json()["raw_token"]
    pub = base64.b64encode(
        Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    resp = client.post(
        "/api/v1/agent/enroll",
        json={"enrollment_token": token, "hostname": f"PC-{uuid.uuid4().hex[:6]}", "os_family": "windows",
              "public_key_ed25519": pub, "agent_version": "0.7.0"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["device_id"])


def _alert(db: Session, tenant: str, device: str, *, severity: str = "critical", at: datetime | None = None) -> Alert:
    alert = Alert(
        tenant_id=uuid.UUID(tenant), device_id=uuid.UUID(device), metric_name="cpu_percent", severity=severity,
        status="open", title="CPU al 98 %", message="Uso de CPU sostenido", metric_value=98.0, threshold_value=90.0,
    )
    if at is not None:
        alert.created_at = at
    db.add(alert)
    db.commit()
    return alert


def _ticket(db: Session, ticket_id: str) -> Ticket:
    db.expire_all()
    return db.execute(select(Ticket).where(Ticket.id == uuid.UUID(ticket_id))).scalar_one()


# --- Lifecycle -----------------------------------------------------------------


def test_create_numbering_and_deadlines(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]

    # Defaults are created on first read (Lima, Mon–Fri 08–18).
    settings = client.get(SETTINGS, headers=h).json()
    assert settings["timezone"] == "America/Lima" and settings["workdays"] == [0, 1, 2, 3, 4]
    assert settings["targets"]["critical"]["calendar"] == "24x7"

    before = datetime.now(timezone.utc)
    first = client.post(TICKETS, headers=h, json={"title": "  Impresora sin red ", "site_id": env["site_a"]})
    assert first.status_code == 201, first.text
    body = first.json()
    assert (body["number"], body["title"], body["status"], body["priority"]) == (1, "Impresora sin red", "new", "medium")
    assert body["site_name"] == "Lima" and [e["kind"] for e in body["events"]] == ["created"]

    crit = client.post(TICKETS, headers=h, json={"title": "Servidor caído", "priority": "critical"}).json()
    assert crit["number"] == 2
    # Critical is 24x7: 30 min / 4 h from now, regardless of office hours.
    response_due = datetime.fromisoformat(crit["response_due_at"])
    resolution_due = datetime.fromisoformat(crit["resolution_due_at"])
    assert timedelta(minutes=29) < response_due - before < timedelta(minutes=31)
    assert timedelta(minutes=239) < resolution_due - before < timedelta(minutes=241)

    # Validation.
    assert client.post(TICKETS, headers=h, json={"title": "   "}).status_code == 422
    assert client.post(TICKETS, headers=h, json={"title": "x", "priority": "urgent"}).status_code == 422
    assert client.post(TICKETS, headers=h, json={"title": "x", "site_id": str(uuid.uuid4())}).status_code == 404
    assert client.post(TICKETS, headers=h, json={"title": "x", "extra": 1}).status_code == 422

    listing = client.get(TICKETS, headers=h, params={"status": "open"}).json()
    assert listing["meta"]["total_items"] == 2
    # Most urgent deadline first.
    assert [t["number"] for t in listing["items"]] == [2, 1]
    assert client.get(TICKETS, headers=h, params={"q": "#1"}).json()["items"][0]["number"] == 1
    assert client.get(TICKETS, headers=h, params={"q": "servidor"}).json()["meta"]["total_items"] == 1
    summary = client.get(f"{TICKETS}/summary", headers=h).json()
    assert summary["open"] == 2 and summary["unassigned"] == 2 and summary["by_priority"]["critical"] == 1


def test_status_flow_pause_and_first_response(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    tid = client.post(TICKETS, headers=h, json={"title": "VPN lenta", "priority": "critical"}).json()["id"]

    # An internal note is not a response to the requester; a comment is.
    note = client.post(f"{TICKETS}/{tid}/comments", headers=h, json={"body": "Revisar logs", "internal": True})
    assert note.status_code == 201 and note.json()["first_responded_at"] is None
    reply = client.post(f"{TICKETS}/{tid}/comments", headers=h, json={"body": "Lo estamos revisando"}).json()
    assert reply["first_responded_at"] is not None
    assert [e["kind"] for e in reply["events"]][-2:] == ["internal_note", "comment"]

    # Invalid transition.
    bad = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "closed"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "TICKET_INVALID_TRANSITION"

    # On hold stops the clock; resuming moves the deadline forward by the pause.
    paused = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "on_hold"}).json()
    assert paused["sla_paused"] is True
    original_due = datetime.fromisoformat(paused["resolution_due_at"])
    ticket = _ticket(db_session, tid)
    ticket.sla_paused_at = utc(ticket.sla_paused_at) - timedelta(minutes=45)  # pretend 45 min on hold
    db_session.commit()
    resumed = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "in_progress"}).json()
    assert resumed["sla_paused"] is False
    shift = datetime.fromisoformat(resumed["resolution_due_at"]) - original_due
    assert timedelta(minutes=44) < shift < timedelta(minutes=46)

    resolved = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "resolved"}).json()
    assert resolved["resolved_at"] is not None
    reopened = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "in_progress"}).json()
    assert reopened["resolved_at"] is None
    client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "resolved"})
    closed = client.patch(f"{TICKETS}/{tid}", headers=h, json={"status": "closed"}).json()
    assert closed["closed_at"] is not None

    # Closed is final.
    assert client.patch(f"{TICKETS}/{tid}", headers=h, json={"title": "x"}).json()["error"]["code"] == "TICKET_CLOSED"
    assert client.post(f"{TICKETS}/{tid}/comments", headers=h, json={"body": "x"}).json()["error"]["code"] == "TICKET_CLOSED"

    # Priority change recomputes deadlines from the opening time.
    other = client.post(TICKETS, headers=h, json={"title": "Correo", "priority": "critical"}).json()
    lowered = client.patch(f"{TICKETS}/{other['id']}", headers=h, json={"priority": "low"}).json()
    assert lowered["priority"] == "low" and lowered["resolution_due_at"] > other["resolution_due_at"]
    assert lowered["events"][-1]["kind"] == "priority_changed"


def test_assignees_and_site_scope(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, auth, tenant = env["h"], env["auth"], env["tenant"]
    tech_id = _user(client, auth, tenant, "tech@desk-a.example.com", "technician",
                    allowed_site_ids=[env["site_b"]])
    reader_id = _user(client, auth, tenant, "reader@desk-a.example.com", "read_only")

    names = {a["email"]: a for a in client.get(f"{TICKETS}/assignees", headers=h).json()}
    assert "tech@desk-a.example.com" in names and "superadmin@example.com" in names
    assert "reader@desk-a.example.com" not in names

    lima = client.post(TICKETS, headers=h, json={"title": "Lima", "site_id": env["site_a"]}).json()
    bad = client.post(TICKETS, headers=h, json={"title": "x", "assignee_user_id": reader_id})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "TICKET_ASSIGNEE_INVALID"
    cusco = client.post(
        TICKETS, headers=h, json={"title": "Cusco", "site_id": env["site_b"], "assignee_user_id": tech_id}
    ).json()
    assert cusco["assignee_name"] == "tech" and [e["kind"] for e in cusco["events"]] == ["created", "assigned"]

    # The technician only sees and works on tickets of their site.
    tech = login("tech@desk-a.example.com", PASSWORD)
    mine = client.get(TICKETS, headers=tech, params={"assignee": "me"}).json()
    assert [t["title"] for t in mine["items"]] == ["Cusco"]
    assert client.get(TICKETS, headers=tech).json()["meta"]["total_items"] == 1
    assert client.get(f"{TICKETS}/{lima['id']}", headers=tech).status_code == 404
    assert client.patch(f"{TICKETS}/{lima['id']}", headers=tech, json={"status": "in_progress"}).status_code == 404
    assert client.post(TICKETS, headers=tech, json={"title": "x", "site_id": env["site_a"]}).status_code == 403
    assert client.post(TICKETS, headers=tech, json={"title": "Sin sucursal"}).status_code == 403
    assert client.post(TICKETS, headers=tech, json={"title": "Cusco 2", "site_id": env["site_b"]}).status_code == 201
    # Settings are for managers only.
    assert client.put(SETTINGS, headers=tech, json={"targets": TARGETS}).status_code == 403

    # Unassign.
    unassigned = client.patch(f"{TICKETS}/{cusco['id']}", headers=h, json={"assignee_user_id": None}).json()
    assert unassigned["assignee_user_id"] is None and unassigned["events"][-1]["kind"] == "assigned"

    # A read-only user can read but not write.
    reader = login("reader@desk-a.example.com", PASSWORD)
    assert client.get(TICKETS, headers=reader).status_code == 200
    assert client.post(TICKETS, headers=reader, json={"title": "x"}).status_code == 403


def test_tenant_isolation(client: TestClient, superadmin_credentials: dict[str, str], login: Any) -> None:
    env = _setup(client, login, superadmin_credentials)
    other = client.post("/api/v1/tenants", headers=env["auth"], json={"slug": "desk-b", "name": "Desk B"}).json()["id"]
    other_h = {**env["auth"], "X-Tenant-ID": other}
    tid = client.post(TICKETS, headers=env["h"], json={"title": "Solo A"}).json()["id"]

    assert client.get(TICKETS, headers=other_h).json()["meta"]["total_items"] == 0
    assert client.get(f"{TICKETS}/{tid}", headers=other_h).status_code == 404
    assert client.post(f"{TICKETS}/{tid}/comments", headers=other_h, json={"body": "x"}).status_code == 404
    # A site of tenant A cannot be used from tenant B; numbering is per tenant.
    assert client.post(TICKETS, headers=other_h, json={"title": "x", "site_id": env["site_a"]}).status_code == 404
    assert client.post(TICKETS, headers=other_h, json={"title": "B"}).json()["number"] == 1


def test_settings_validation_and_business_deadlines(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    base = {"timezone": "America/Bogota", "workdays": [0, 1, 2, 3, 4], "business_start": "09:00",
            "business_end": "17:00", "holidays": ["2026-12-25"], "targets": TARGETS}

    assert client.put(SETTINGS, headers=h, json={**base, "timezone": "Mars/Base"}).status_code == 422
    assert client.put(SETTINGS, headers=h, json={**base, "business_end": "08:00"}).status_code == 422
    assert client.put(SETTINGS, headers=h, json={**base, "workdays": [7]}).status_code == 422
    missing = {k: v for k, v in TARGETS.items() if k != "low"}
    assert client.put(SETTINGS, headers=h, json={**base, "targets": missing}).status_code == 422
    inverted = {**TARGETS, "high": {"response_minutes": 120, "resolution_minutes": 60, "calendar": "business"}}
    assert client.put(SETTINGS, headers=h, json={**base, "targets": inverted}).status_code == 422
    assert client.put(SETTINGS, headers=h, json={**base, "escalation_user_id": str(uuid.uuid4())}).status_code == 400

    saved = client.put(SETTINGS, headers=h, json=base)
    assert saved.status_code == 200, saved.text
    assert saved.json()["holidays"] == ["2026-12-25"] and saved.json()["business_start"] == "09:00"

    # A business-hours target lands inside the configured window.
    ticket = client.post(TICKETS, headers=h, json={"title": "Alta", "priority": "high"}).json()
    from zoneinfo import ZoneInfo

    due = datetime.fromisoformat(ticket["response_due_at"]).astimezone(ZoneInfo("America/Bogota"))
    assert due.weekday() < 5 and (9, 0) <= (due.hour, due.minute) <= (17, 0)


# --- Alerts, SLA sweep and escalation ------------------------------------------


def test_ticket_from_alert_and_automation(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, tenant = env["h"], env["tenant"]
    device = _enroll(client, h, env["site_a"])
    warning = _alert(db_session, tenant, device, severity="warning")

    resp = client.post(f"{TICKETS}/from-alert/{warning.id}", headers=h)
    assert resp.status_code == 201, resp.text
    t = resp.json()
    assert (t["source"], t["priority"], t["device_id"], t["site_id"]) == ("alert", "high", device, env["site_a"])
    assert t["alert_status"] == "open"
    dup = client.post(f"{TICKETS}/from-alert/{warning.id}", headers=h)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "ALERT_ALREADY_TICKETED"
    assert client.post(f"{TICKETS}/from-alert/{uuid.uuid4()}", headers=h).status_code == 404

    # Automation is off by default; when switched on it only takes new critical alerts.
    old_critical = _alert(db_session, tenant, device, at=datetime.now(timezone.utc) - timedelta(hours=1))
    now = datetime.now(timezone.utc)
    assert auto_tickets_for_alerts(db_session, now) == 0
    on = client.put(SETTINGS, headers=h, json={"targets": TARGETS, "auto_ticket_critical_alerts": True})
    assert on.status_code == 200 and on.json()["auto_ticket_critical_alerts"] is True
    new_critical = _alert(db_session, tenant, device, at=datetime.now(timezone.utc) + timedelta(seconds=1))
    _alert(db_session, tenant, device, severity="warning", at=datetime.now(timezone.utc) + timedelta(seconds=1))

    assert auto_tickets_for_alerts(db_session, now) == 1
    db_session.commit()
    assert auto_tickets_for_alerts(db_session, now) == 0  # idempotent
    auto = db_session.execute(select(Ticket).where(Ticket.alert_id == new_critical.id)).scalar_one()
    assert (auto.priority, auto.source, auto.created_by_user_id) == ("critical", "alert", None)
    assert db_session.execute(select(Ticket).where(Ticket.alert_id == old_critical.id)).first() is None


def test_sla_sweep_flags_breaches_and_escalates(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, auth, tenant = env["h"], env["auth"], env["tenant"]
    lead = _user(client, auth, tenant, "lead@desk-a.example.com", "tenant_admin")
    assert client.put(SETTINGS, headers=h, json={"targets": TARGETS, "escalation_user_id": lead}).status_code == 200

    late = client.post(TICKETS, headers=h, json={"title": "Caído", "priority": "critical"}).json()["id"]
    answered = client.post(TICKETS, headers=h, json={"title": "Atendido", "priority": "critical"}).json()["id"]
    client.post(f"{TICKETS}/{answered}/comments", headers=h, json={"body": "En camino"})
    on_hold = client.post(TICKETS, headers=h, json={"title": "Esperando", "priority": "critical"}).json()["id"]
    client.patch(f"{TICKETS}/{on_hold}", headers=h, json={"status": "on_hold"})

    now = datetime.now(timezone.utc)
    assert sla_sweep(db_session, now) == 0  # nothing due yet

    # 1 h later: the unanswered ticket missed its 30 min response target.
    assert sla_sweep(db_session, now + timedelta(hours=1)) == 1
    db_session.commit()
    t = _ticket(db_session, late)
    assert (t.response_breached, t.resolution_breached, t.escalation_level) == (True, False, 1)
    assert str(t.escalated_to_user_id) == lead
    assert _ticket(db_session, answered).response_breached is False
    assert _ticket(db_session, on_hold).response_breached is False  # paused clocks are not swept

    # 5 h later: both open tickets missed resolution; the sweep is idempotent.
    assert sla_sweep(db_session, now + timedelta(hours=5)) == 2
    db_session.commit()
    assert sla_sweep(db_session, now + timedelta(hours=5)) == 0
    t = _ticket(db_session, late)
    assert (t.resolution_breached, t.escalation_level) == (True, 2)
    kinds = [
        e.kind for e in db_session.execute(
            select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.created_at, TicketEvent.id)
        ).scalars()
    ]
    assert kinds.count("sla_breached") == 2 and kinds.count("escalated") == 1

    breached = client.get(TICKETS, headers=h, params={"breached": True}).json()
    assert {i["id"] for i in breached["items"]} == {late, answered}
    assert client.get(f"{TICKETS}/summary", headers=h).json()["breached"] == 2
