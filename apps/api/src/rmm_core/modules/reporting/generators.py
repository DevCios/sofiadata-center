"""One pure generator per report type (Stage 7 S7.3).

Each one reads only what the scope allows and returns a `ReportData`; the
renderers turn it into CSV or HTML. Generators never write.
"""

from __future__ import annotations

import math
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session

from rmm_core.modules.devices.models import Device
from rmm_core.modules.monitoring.models import DeviceInventory, DeviceMetricSample
from rmm_core.modules.network.models import NetworkDevice, NetworkSample
from rmm_core.modules.reporting.scope import ReportScope
from rmm_core.modules.sites.models import Site
from rmm_core.modules.software.compliance import compliance_report
from rmm_core.modules.tickets.models import OPEN_STATUSES, Ticket
from rmm_core.modules.users.models import User

# An endpoint counts as available in a 15-minute slot when it sent at least one
# metrics sample in it (the agent sends one per heartbeat, every 30 s).
AVAILABILITY_SLOT_SECONDS = 900

Cell = str | int | float | bool | datetime | None

_STATE = {
    "online": "En línea",
    "offline": "Desconectado",
    "revoked": "Revocado",
    "up": "En línea",
    "down": "Caído",
    "unknown": "Sin datos",
    "disabled": "Desactivado",
}


def _state(value: str) -> str:
    return _STATE.get(value, value)


@dataclass(frozen=True)
class ReportParams:
    site_id: uuid.UUID | None
    period_days: int
    tz: ZoneInfo
    now: datetime

    @property
    def period_start(self) -> datetime:
        return self.now - timedelta(days=self.period_days)


@dataclass
class ReportData:
    title: str
    columns: list[str]
    rows: list[list[Cell]] = field(default_factory=list)
    summary: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    uses_period: bool = True


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f} %"


def _site_filter(scope: ReportScope, params: ReportParams) -> tuple[uuid.UUID, ...] | None:
    return scope.effective_sites(params.site_id)


def _slot_expr(db: Session, column: Any) -> Any:
    """Index of the 15-minute slot of a timestamp, in SQL (PostgreSQL or SQLite)."""
    if db.get_bind().dialect.name == "postgresql":
        return func.floor(func.extract("epoch", column) / AVAILABILITY_SLOT_SECONDS)
    return cast(func.strftime("%s", column), Integer) / AVAILABILITY_SLOT_SECONDS


# --- Availability -----------------------------------------------------------------


def availability(db: Session, scope: ReportScope, params: ReportParams) -> ReportData:
    sites = _site_filter(scope, params)
    start, end = params.period_start, params.now
    data = ReportData(
        title="Disponibilidad de equipos y red",
        columns=["Tipo", "Nombre", "Sucursal", "Estado actual", "Disponibilidad (%)", "Última actividad"],
    )

    devices_stmt = (
        select(Device, Site.name)
        .outerjoin(Site, Site.id == Device.site_id)
        .where(Device.tenant_id == scope.tenant_id, Device.revoked_at.is_(None), Device.created_at < end)
        .order_by(Device.hostname)
    )
    if sites is not None:
        devices_stmt = devices_stmt.where(Device.site_id.in_(list(sites)))
    devices = db.execute(devices_stmt).all()
    slots: dict[uuid.UUID, int] = {}
    if devices:
        slot = _slot_expr(db, DeviceMetricSample.collected_at)
        slots = {
            device_id: int(count)
            for device_id, count in db.execute(
                select(DeviceMetricSample.device_id, func.count(func.distinct(slot)))
                .where(
                    DeviceMetricSample.tenant_id == scope.tenant_id,
                    DeviceMetricSample.device_id.in_([d.id for d, _ in devices]),
                    DeviceMetricSample.collected_at >= start,
                    DeviceMetricSample.collected_at < end,
                )
                .group_by(DeviceMetricSample.device_id)
            ).all()
        }
    endpoint_values: list[float] = []
    for device, site_name in devices:
        window_start = max(start, _utc(device.created_at))
        expected = math.ceil((end - window_start).total_seconds() / AVAILABILITY_SLOT_SECONDS)
        value = min(100.0, 100 * slots.get(device.id, 0) / expected) if expected > 0 else None
        if value is not None:
            endpoint_values.append(value)
        data.rows.append(
            ["Equipo", device.hostname, site_name or "", _state(device.status),
             None if value is None else round(value, 1), device.last_seen_at]
        )

    network_values: list[float] = []
    if scope.can("network:read"):
        nd_stmt = (
            select(NetworkDevice, Site.name)
            .join(Site, Site.id == NetworkDevice.site_id)
            .where(NetworkDevice.tenant_id == scope.tenant_id)
            .order_by(NetworkDevice.name)
        )
        if sites is not None:
            nd_stmt = nd_stmt.where(NetworkDevice.site_id.in_(list(sites)))
        network = db.execute(nd_stmt).all()
        counts = {
            nd_id: (int(total), int(up or 0))
            for nd_id, total, up in db.execute(
                select(
                    NetworkSample.network_device_id,
                    func.count(),
                    func.sum(case((NetworkSample.reachable.is_(True), 1), else_=0)),
                )
                .where(
                    NetworkSample.tenant_id == scope.tenant_id,
                    NetworkSample.collected_at >= start,
                    NetworkSample.collected_at < end,
                )
                .group_by(NetworkSample.network_device_id)
            ).all()
        }
        for nd, site_name in network:
            total, up = counts.get(nd.id, (0, 0))
            value = 100 * up / total if total else None
            if value is not None:
                network_values.append(value)
            data.rows.append(
                ["Red", f"{nd.name} ({nd.address})", site_name, _state(nd.status if nd.enabled else "disabled"),
                 None if value is None else round(value, 1), nd.last_up_at]
            )
    else:
        data.notes.append("Sin permiso network:read: el reporte no incluye equipos de red.")

    def avg(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    data.summary = [
        ("Equipos", str(len(devices))),
        ("Disponibilidad media de equipos", _pct(avg(endpoint_values))),
        ("Equipos de red", str(sum(1 for r in data.rows if r[0] == "Red"))),
        ("Disponibilidad media de red", _pct(avg(network_values))),
    ]
    data.notes.append(
        "Equipos: porcentaje de intervalos de 15 minutos con al menos un envío de métricas del agente, "
        "desde el inicio del periodo o el enrolamiento. Red: sondeos con respuesta sobre el total de sondeos."
    )
    return data


# --- Patch compliance -------------------------------------------------------------

_COMPLIANCE_LABEL = {
    "compliant": "Cumple",
    "non_compliant": "No cumple",
    "stale": "Escaneo antiguo",
    "unknown": "Sin datos",
}


def patch_compliance(db: Session, scope: ReportScope, params: ReportParams) -> ReportData:
    report = compliance_report(
        db, tenant_id=scope.tenant_id, allowed_site_ids=scope.allowed_site_ids, site_id=params.site_id,
        now=params.now,
    )
    data = ReportData(
        title="Cumplimiento de parches de Windows",
        columns=["Equipo", "Sucursal", "Estado", "Pendientes", "Bloqueantes", "Reinicio pendiente",
                 "Último escaneo", "Motivos"],
        uses_period=False,
    )
    for d in report.devices:
        data.rows.append(
            [d.hostname, d.site_name or "", _COMPLIANCE_LABEL.get(d.status, d.status), d.pending_count,
             d.blocking_count, d.reboot_required, d.scanned_at, "; ".join(d.reasons)]
        )
    data.summary = [
        ("Equipos Windows", str(report.total)),
        ("Cumplimiento", _pct(report.compliance_percent)),
        *((_COMPLIANCE_LABEL[k], str(v)) for k, v in report.counts.items()),
    ]
    return data


# --- Inventory --------------------------------------------------------------------


def inventory(db: Session, scope: ReportScope, params: ReportParams) -> ReportData:
    sites = _site_filter(scope, params)
    stmt = (
        select(Device, Site.name, DeviceInventory)
        .outerjoin(Site, Site.id == Device.site_id)
        .outerjoin(
            DeviceInventory,
            (DeviceInventory.device_id == Device.id) & (DeviceInventory.tenant_id == Device.tenant_id),
        )
        .where(Device.tenant_id == scope.tenant_id, Device.revoked_at.is_(None))
        .order_by(Device.hostname)
    )
    if sites is not None:
        stmt = stmt.where(Device.site_id.in_(list(sites)))
    rows = db.execute(stmt).all()
    data = ReportData(
        title="Inventario de equipos",
        columns=["Equipo", "Sucursal", "Sistema", "Versión", "Arquitectura", "Núcleos CPU", "Versión del agente",
                 "Estado", "Última conexión", "Programas instalados", "Inventario actualizado"],
        uses_period=False,
    )
    by_os: Counter[str] = Counter()
    for device, site_name, inv in rows:
        hardware = inv.hardware if inv else {}
        cores = hardware.get("cpu_cores") if isinstance(hardware, dict) else None
        by_os[device.os_family] += 1
        data.rows.append(
            [device.hostname, site_name or "", device.os_family, device.os_version, device.arch,
             cores if isinstance(cores, int) else None, device.agent_version, _state(device.status), device.last_seen_at,
             len(inv.software) if inv else None, inv.collected_at if inv else None]
        )
    data.summary = [("Equipos", str(len(rows))), *((f"Sistema {k}", str(v)) for k, v in sorted(by_os.items()))]
    return data


# --- Tickets and SLA --------------------------------------------------------------

_PRIORITY = {"critical": "Crítica", "high": "Alta", "medium": "Media", "low": "Baja"}
_STATUS = {"new": "Nuevo", "in_progress": "En curso", "on_hold": "En espera", "resolved": "Resuelto",
           "closed": "Cerrado"}


def _met(done_at: datetime | None, due: datetime, breached: bool, now: datetime) -> str:
    """'Sí' / 'No' / 'Pendiente' for one SLA target."""
    if done_at is not None:
        return "No" if breached or _utc(done_at) > _utc(due) else "Sí"
    return "No" if breached or now > _utc(due) else "Pendiente"


def tickets_sla(db: Session, scope: ReportScope, params: ReportParams) -> ReportData:
    sites = _site_filter(scope, params)
    stmt = (
        select(Ticket, Site.name, User.full_name)
        .outerjoin(Site, Site.id == Ticket.site_id)
        .outerjoin(User, User.id == Ticket.assignee_user_id)
        .where(
            Ticket.tenant_id == scope.tenant_id,
            Ticket.created_at >= params.period_start,
            Ticket.created_at < params.now,
        )
        .order_by(Ticket.number)
    )
    if sites is not None:
        stmt = stmt.where(Ticket.site_id.in_(list(sites)))
    rows = db.execute(stmt).all()
    data = ReportData(
        title="Tickets y cumplimiento de SLA",
        columns=["Número", "Título", "Prioridad", "Estado", "Origen", "Sucursal", "Asignado", "Creado",
                 "Primera respuesta", "Respuesta en plazo", "Resuelto", "Resolución en plazo", "Nivel de escalado"],
    )
    response = Counter[str]()
    resolution = Counter[str]()
    by_priority = Counter[str]()
    open_count = 0
    for t, site_name, assignee in rows:
        resp = _met(t.first_responded_at, t.response_due_at, t.response_breached, params.now)
        resol = _met(t.resolved_at, t.resolution_due_at, t.resolution_breached, params.now)
        response[resp] += 1
        resolution[resol] += 1
        by_priority[t.priority] += 1
        open_count += t.status in OPEN_STATUSES
        data.rows.append(
            [t.number, t.title, _PRIORITY.get(t.priority, t.priority), _STATUS.get(t.status, t.status),
             "Alerta" if t.source == "alert" else "Manual", site_name or "", assignee or "", t.created_at,
             t.first_responded_at, resp, t.resolved_at, resol, t.escalation_level]
        )

    def rate(c: Counter[str]) -> float | None:
        decided = c["Sí"] + c["No"]
        return 100 * c["Sí"] / decided if decided else None

    data.summary = [
        ("Tickets del periodo", str(len(rows))),
        ("Abiertos", str(open_count)),
        ("Respuesta en plazo", _pct(rate(response))),
        ("Resolución en plazo", _pct(rate(resolution))),
        *((f"Prioridad {_PRIORITY[p]}", str(by_priority[p])) for p in _PRIORITY if by_priority[p]),
    ]
    data.notes.append("El porcentaje en plazo solo cuenta los objetivos ya decididos (cumplidos o vencidos).")
    return data


GENERATORS: dict[str, Callable[[Session, ReportScope, ReportParams], ReportData]] = {
    "availability": availability,
    "patch_compliance": patch_compliance,
    "inventory": inventory,
    "tickets_sla": tickets_sla,
}

TITLES = {
    "availability": "Disponibilidad de equipos y red",
    "patch_compliance": "Cumplimiento de parches de Windows",
    "inventory": "Inventario de equipos",
    "tickets_sla": "Tickets y cumplimiento de SLA",
}
