"""Stage 7 S7.3: reports on demand and scheduled (ADR-0010)."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from rmm_core.modules.devices.models import Device
from rmm_core.modules.monitoring.models import DeviceMetricSample
from rmm_core.modules.reporting import service as report_service
from rmm_core.modules.reporting.generators import ReportData
from rmm_core.modules.reporting.models import ReportRun, ReportSchedule
from rmm_core.modules.reporting.render import Header, render_csv, render_html
from rmm_core.modules.reporting.service import next_run_after, purge_expired_runs, run_due_schedules
from rmm_core.modules.users.models import User
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Reports!Password2026"  # noqa: S105
RUNS = "/api/v1/reports/runs"
SCHEDULES = "/api/v1/reports/schedules"
LIMA = ZoneInfo("America/Lima")
NY = ZoneInfo("America/New_York")


# --- Pure parts -------------------------------------------------------------------


def test_next_run_daily_weekly_monthly_and_dst() -> None:
    at = datetime(2026, 12, 7, 6, 0, tzinfo=LIMA)  # Monday 06:00 Lima
    assert next_run_after("daily", 7, 0, 1, "America/Lima", at) == datetime(2026, 12, 7, 7, 0, tzinfo=LIMA)
    assert next_run_after("daily", 7, 0, 1, "America/Lima", at + timedelta(hours=1)) == datetime(
        2026, 12, 8, 7, 0, tzinfo=LIMA
    )
    # Friday (4) at 07:00.
    assert next_run_after("weekly", 7, 4, 1, "America/Lima", at) == datetime(2026, 12, 11, 7, 0, tzinfo=LIMA)
    # Day 1 of the next month.
    assert next_run_after("monthly", 7, 0, 1, "America/Lima", at) == datetime(2027, 1, 1, 7, 0, tzinfo=LIMA)
    # 07:00 New York stays 07:00 local across the DST change (12:00 UTC -> 11:00 UTC).
    before = next_run_after("daily", 7, 0, 1, "America/New_York", datetime(2026, 3, 7, 8, 0, tzinfo=NY))
    after = next_run_after("daily", 7, 0, 1, "America/New_York", before)
    assert before == datetime(2026, 3, 8, 7, 0, tzinfo=NY) and before.astimezone(timezone.utc).hour == 11
    assert after.astimezone(NY).hour == 7 and after.astimezone(timezone.utc).hour == 11
    assert next_run_after("daily", 7, 0, 1, "America/New_York", datetime(2026, 3, 6, 8, 0, tzinfo=NY)).astimezone(
        timezone.utc
    ).hour == 12


def test_renderers_neutralise_formulas_and_escape_html() -> None:
    data = ReportData(
        title="Prueba <b>",
        columns=["Nombre", "Valor"],
        rows=[["=HYPERLINK(\"http://x\")", 1.25], ["<script>alert(1)</script>", None], ["-2+3", True]],
        summary=[("Total", "3")],
    )
    header = Header("ACME & Co", "Todas las sucursales", None, datetime(2026, 12, 6, tzinfo=timezone.utc), LIMA)
    csv_bytes = render_csv(data, header)
    assert csv_bytes.startswith("﻿".encode())
    text = csv_bytes.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'-2+3" in text and "1.2" in text and "Sí" in text
    html = render_html(data, header).decode()
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "ACME &amp; Co" in html and "Prueba &lt;b&gt;" in html
    assert "2026-12-05 19:00" in html  # midnight UTC shown in Lima time


# --- API helpers ------------------------------------------------------------------


def _setup(client: TestClient, login: Any, creds: dict[str, str], slug: str = "rep-a") -> dict[str, Any]:
    auth = login(creds["email"], creds["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": slug, "name": slug.upper()}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}
    site_a = client.post("/api/v1/sites", headers=h, json={"code": "LIM", "name": "Lima"}).json()["id"]
    site_b = client.post("/api/v1/sites", headers=h, json={"code": "CUS", "name": "Cusco"}).json()["id"]
    return {"auth": auth, "tenant": tenant, "h": h, "site_a": site_a, "site_b": site_b}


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


def _user(client: TestClient, auth: dict[str, str], tenant: str, email: str, role: str, **kw: Any) -> str:
    resp = client.post(
        "/api/v1/users",
        headers=auth,
        json={"email": email, "full_name": email.split("@")[0], "password": PASSWORD, "role_code": role,
              "tenant_id": tenant, **kw},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def _run(client: TestClient, h: dict[str, str], **body: Any) -> dict[str, Any]:
    resp = client.post(RUNS, headers=h, json={"timezone": "America/Lima", **body})
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


# --- On demand ----------------------------------------------------------------------


def test_inventory_and_download(client: TestClient, superadmin_credentials: dict[str, str], login: Any) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    _enroll(client, h, env["site_a"], "PC-LIMA-01")
    _enroll(client, h, env["site_b"], "=CUSCO()")  # hostile hostname

    run = _run(client, h, report_type="inventory", format="csv")
    assert (run["status"], run["row_count"], run["period_days"]) == ("completed", 2, None)
    assert run["requested_by_name"] == "Platform Superadmin" and "Equipos: 2" in run["summary"]
    dl = client.get(f"{RUNS}/{run['id']}/download", headers=h)
    assert dl.status_code == 200
    assert dl.headers["content-disposition"].startswith('attachment; filename="inventory-')
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in dl.headers["content-security-policy"]
    assert dl.headers["x-report-sha256"] == run["sha256"]
    body = dl.content.decode("utf-8-sig")
    assert body.splitlines()[0].startswith("Equipo,Sucursal,Sistema")
    assert "PC-LIMA-01,Lima,windows" in body and "'=CUSCO()" in body

    one_site = _run(client, h, report_type="inventory", format="html", site_id=env["site_b"])
    assert one_site["row_count"] == 1 and one_site["site_name"] == "Cusco"
    html = client.get(f"{RUNS}/{one_site['id']}/download", headers=h).text
    assert "Sucursal: Cusco" in html and "=CUSCO()" in html and "PC-LIMA-01" not in html

    listing = client.get(RUNS, headers=h).json()
    assert listing["meta"]["total_items"] == 2 and listing["items"][0]["id"] == one_site["id"]
    assert client.post(RUNS, headers=h, json={"report_type": "inventory", "timezone": "Mars/Base"}).status_code == 422
    assert client.post(RUNS, headers=h, json={"report_type": "x"}).status_code == 422
    assert client.post(RUNS, headers=h, json={"report_type": "inventory", "period_days": 91}).status_code == 422
    assert client.post(
        RUNS, headers=h, json={"report_type": "inventory", "site_id": str(uuid.uuid4())}
    ).status_code == 404


def test_availability_counts_reporting_slots(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    device_id = uuid.UUID(_enroll(client, env["h"], env["site_a"], "PC-DISP"))
    now = datetime.now(timezone.utc)
    device = db_session.execute(select(Device).where(Device.id == device_id)).scalar_one()
    device.created_at = now - timedelta(hours=2)  # 8 slots of 15 min
    for minutes in (5, 20, 35, 50):  # four distinct slots in the first hour
        db_session.add(
            DeviceMetricSample(tenant_id=uuid.UUID(env["tenant"]), device_id=device_id,
                               collected_at=now - timedelta(hours=2) + timedelta(minutes=minutes))
        )
    db_session.commit()
    run = _run(client, env["h"], report_type="availability", format="csv", period_days=1)
    assert run["status"] == "completed" and run["period_days"] == 1
    rows = client.get(f"{RUNS}/{run['id']}/download", headers=env["h"]).content.decode("utf-8-sig").splitlines()
    device_row = next(r for r in rows if "PC-DISP" in r)
    value = float(device_row.split(",")[4])
    assert 40.0 <= value <= 60.0  # 4 of ~8 slots
    assert "Disponibilidad media de equipos" in run["summary"]


def test_tickets_sla_report(client: TestClient, superadmin_credentials: dict[str, str], login: Any) -> None:
    env = _setup(client, login, superadmin_credentials)
    h = env["h"]
    answered = client.post("/api/v1/tickets", headers=h, json={"title": "Respondido", "priority": "critical",
                                                                "site_id": env["site_a"]}).json()
    client.post(f"/api/v1/tickets/{answered['id']}/comments", headers=h, json={"body": "En camino"})
    client.post("/api/v1/tickets", headers=h, json={"title": "Pendiente", "priority": "low"})

    run = _run(client, h, report_type="tickets_sla", format="csv", period_days=7)
    assert run["row_count"] == 2
    assert "Tickets del periodo: 2" in run["summary"] and "Respuesta en plazo: 100.0 %" in run["summary"]
    body = client.get(f"{RUNS}/{run['id']}/download", headers=h).content.decode("utf-8-sig")
    assert "Respondido,Crítica,Nuevo,Manual,Lima" in body
    pending = next(line for line in body.splitlines() if line.startswith("2,"))
    assert ",Pendiente," in pending

    compliance = _run(client, h, report_type="patch_compliance", format="html")
    assert compliance["status"] == "completed" and compliance["row_count"] == 0


def test_scope_permissions_and_isolation(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, auth, tenant = env["h"], env["auth"], env["tenant"]
    _enroll(client, h, env["site_a"], "PC-LIMA")
    _enroll(client, h, env["site_b"], "PC-CUSCO")
    _user(client, auth, tenant, "tech@rep-a.example.com", "technician", allowed_site_ids=[env["site_b"]])
    _user(client, auth, tenant, "reader@rep-a.example.com", "read_only")
    admin_run = _run(client, h, report_type="inventory", format="csv")

    tech = login("tech@rep-a.example.com", PASSWORD)
    # Without a site the report is limited to the technician's sites.
    own_resp = client.post(RUNS, headers=tech, json={"report_type": "inventory", "format": "csv"})
    assert own_resp.status_code == 201, own_resp.text
    own = own_resp.json()
    assert own["row_count"] == 1
    assert "PC-CUSCO" in client.get(f"{RUNS}/{own['id']}/download", headers=tech).text
    denied = client.post(RUNS, headers=tech, json={"report_type": "inventory", "site_id": env["site_a"]})
    assert denied.status_code == 403
    # The tenant-wide run of the admin is invisible to the technician...
    assert [r["id"] for r in client.get(RUNS, headers=tech).json()["items"]] == [own["id"]]
    assert client.get(f"{RUNS}/{admin_run['id']}/download", headers=tech).status_code == 404
    # ...while the admin sees both.
    assert client.get(RUNS, headers=h).json()["meta"]["total_items"] == 2
    # Technicians cannot schedule or delete.
    schedule = {"name": "Diario", "report_type": "inventory", "frequency": "daily", "site_id": env["site_b"]}
    assert client.post(SCHEDULES, headers=tech, json=schedule).status_code == 403
    assert client.delete(f"{RUNS}/{own['id']}", headers=tech).status_code == 403

    reader = login("reader@rep-a.example.com", PASSWORD)
    assert client.post(RUNS, headers=reader, json={"report_type": "tickets_sla"}).status_code == 201

    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "rep-b", "name": "Rep B"}).json()["id"]
    other_h = {**auth, "X-Tenant-ID": other}
    assert client.get(RUNS, headers=other_h).json()["meta"]["total_items"] == 0
    assert client.get(f"{RUNS}/{admin_run['id']}/download", headers=other_h).status_code == 404
    assert client.post(RUNS, headers=other_h, json={"report_type": "inventory", "site_id": env["site_a"]}
                       ).status_code == 404

    assert client.delete(f"{RUNS}/{admin_run['id']}", headers=h).status_code == 204
    assert client.get(f"{RUNS}/{admin_run['id']}/download", headers=h).status_code == 404


def test_too_large_report_is_stored_as_failed(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup(client, login, superadmin_credentials)
    _enroll(client, env["h"], None, "PC-1")
    _enroll(client, env["h"], None, "PC-2")
    monkeypatch.setattr(report_service, "MAX_ROWS", 1)
    run = _run(client, env["h"], report_type="inventory")
    assert run["status"] == "failed" and "filas" in run["error"]
    resp = client.get(f"{RUNS}/{run['id']}/download", headers=env["h"])
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "REPORT_NOT_AVAILABLE"


# --- Scheduled ----------------------------------------------------------------------


def test_schedules_run_once_per_slot_and_follow_the_owner(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, db_session: Session
) -> None:
    env = _setup(client, login, superadmin_credentials)
    h, auth, tenant = env["h"], env["auth"], env["tenant"]
    _enroll(client, h, env["site_a"], "PC-LIMA")
    manager_id = _user(client, auth, tenant, "admin@rep-a.example.com", "tenant_admin")
    manager = login("admin@rep-a.example.com", PASSWORD)

    base = {"name": "Inventario semanal", "report_type": "inventory", "format": "csv", "frequency": "weekly",
            "hour": 7, "weekday": 0, "timezone": "America/Lima"}
    assert client.post(SCHEDULES, headers=manager, json={**base, "hour": 24}).status_code == 422
    assert client.post(SCHEDULES, headers=manager, json={**base, "day_of_month": 31}).status_code == 422
    created = client.post(SCHEDULES, headers=manager, json=base)
    assert created.status_code == 201, created.text
    sched = created.json()
    assert sched["owner_name"] == "admin" and sched["enabled"] is True
    due = datetime.fromisoformat(sched["next_run_at"])
    assert due.astimezone(LIMA).weekday() == 0 and due.astimezone(LIMA).hour == 7

    # Due: exactly one run for the slot, even if the sweep runs again.
    assert run_due_schedules(db_session, due + timedelta(minutes=1)) == 1
    db_session.commit()
    assert run_due_schedules(db_session, due + timedelta(minutes=2)) == 0
    # A second worker that still sees the old slot cannot generate it twice.
    row = db_session.execute(select(ReportSchedule).where(ReportSchedule.id == uuid.UUID(sched["id"]))).scalar_one()
    row.next_run_at = due
    db_session.commit()
    assert run_due_schedules(db_session, due + timedelta(minutes=3)) == 0
    db_session.commit()
    runs = db_session.execute(select(ReportRun).where(ReportRun.schedule_id == row.id)).scalars().all()
    assert len(runs) == 1 and runs[0].scheduled_for is not None and runs[0].requested_by_user_id is None
    listed = client.get(RUNS, headers=manager).json()["items"][0]
    assert listed["schedule_name"] == "Inventario semanal" and listed["period_days"] is None

    # The owner loses access: the next run fails and the schedule is disabled.
    db_session.expire_all()
    owner = db_session.execute(select(User).where(User.id == uuid.UUID(manager_id))).scalar_one()
    owner.is_active = False
    db_session.commit()
    nxt = datetime.fromisoformat(client.get(SCHEDULES, headers=h).json()[0]["next_run_at"])
    assert run_due_schedules(db_session, nxt + timedelta(minutes=1)) == 0
    db_session.commit()
    after = client.get(SCHEDULES, headers=h).json()[0]
    assert after["enabled"] is False and after["last_status"] == "failed" and "inactivo" in after["last_error"]

    # Saving it again makes the editor the owner and re-enables it.
    edited = client.put(f"{SCHEDULES}/{sched['id']}", headers=h, json={**base, "frequency": "daily"}).json()
    assert edited["enabled"] is True and edited["owner_name"] == "Platform Superadmin" and edited["last_error"] is None

    # Deleting the schedule keeps its runs.
    assert client.delete(f"{SCHEDULES}/{sched['id']}", headers=h).status_code == 204
    db_session.expire_all()
    kept = db_session.execute(select(ReportRun).where(ReportRun.id == runs[0].id)).scalar_one()
    assert kept.schedule_id is None

    # Retention.
    kept.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert purge_expired_runs(db_session, datetime.now(timezone.utc)) == 1
