"""Report generation, scheduling and retention (Stage 7 S7.3, ADR-0010)."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.reporting.generators import GENERATORS, TITLES, ReportParams
from rmm_core.modules.reporting.models import ReportRun, ReportSchedule
from rmm_core.modules.reporting.render import Header, render_csv, render_html
from rmm_core.modules.reporting.scope import SOURCE_PERMISSION, ReportScope, owner_scope
from rmm_core.modules.sites.models import Site
from rmm_core.modules.tenants.models import Tenant

logger = logging.getLogger(__name__)

MAX_ROWS = 20_000
MAX_BYTES = 10 * 1024 * 1024
RETENTION_DAYS = 90
# Period covered by each scheduled run, ending at the scheduled time.
SCHEDULE_PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}
CONTENT_TYPES = {"csv": "text/csv; charset=utf-8", "html": "text/html; charset=utf-8"}


class ReportError(Exception):
    """A report that cannot be produced; the message is shown to the user."""


def utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


# --- Scheduling -------------------------------------------------------------------


def _matches(frequency: str, day: date, weekday: int, day_of_month: int) -> bool:
    if frequency == "weekly":
        return day.weekday() == weekday
    if frequency == "monthly":
        return day.day == day_of_month
    return True


def next_run_after(
    frequency: str, hour: int, weekday: int, day_of_month: int, tz_name: str, after: datetime
) -> datetime:
    """First scheduled instant strictly after `after`, as UTC.

    The time is local to `tz_name`, so a daily 07:00 report stays at 07:00
    across daylight saving changes.
    """
    tz = ZoneInfo(tz_name)
    day = utc(after).astimezone(tz).date()
    for _ in range(62):
        if _matches(frequency, day, weekday, day_of_month):
            candidate = datetime.combine(day, time(hour), tzinfo=tz).astimezone(timezone.utc)
            if candidate > utc(after):
                return candidate
        day += timedelta(days=1)
    raise ReportError("No se pudo calcular la próxima ejecución.")  # unreachable with valid input


def schedule_next_run(schedule: ReportSchedule, after: datetime) -> datetime:
    return next_run_after(
        schedule.frequency, schedule.hour, schedule.weekday, schedule.day_of_month, schedule.timezone, after
    )


# --- Generation -------------------------------------------------------------------


def _scope_label(db: Session, scope: ReportScope, site_id: uuid.UUID | None) -> str:
    if site_id is not None:
        name = db.execute(select(Site.name).where(Site.id == site_id)).scalar_one_or_none()
        return f"Sucursal: {name or site_id}"
    if scope.allowed_site_ids is not None:
        return f"Sucursales permitidas ({len(scope.allowed_site_ids)})"
    return "Todas las sucursales"


def generate_run(
    db: Session,
    scope: ReportScope,
    *,
    report_type: str,
    fmt: str,
    site_id: uuid.UUID | None,
    period_days: int,
    tz_name: str,
    now: datetime,
    requested_by: uuid.UUID | None,
    schedule: ReportSchedule | None = None,
    scheduled_for: datetime | None = None,
) -> ReportRun:
    """Generate a report and store it. A too-large report is stored as failed."""
    if not scope.can_generate(report_type):
        raise ReportError(f"Sin permiso para este reporte ({SOURCE_PERMISSION[report_type]}).")
    if not scope.site_allowed(site_id):
        raise ReportError("La sucursal está fuera del alcance del usuario.")
    tz = ZoneInfo(tz_name)
    params = ReportParams(site_id=site_id, period_days=period_days, tz=tz, now=now)
    effective = scope.effective_sites(site_id)
    run = ReportRun(
        tenant_id=scope.tenant_id,
        schedule_id=schedule.id if schedule else None,
        scheduled_for=scheduled_for,
        report_type=report_type,
        format=fmt,
        title=TITLES[report_type],
        params={"site_id": site_id and str(site_id), "period_days": period_days, "timezone": tz_name},
        scope_site_ids=None if effective is None else sorted(str(s) for s in effective),
        requested_by_user_id=requested_by,
        status="completed",
        expires_at=now + timedelta(days=RETENTION_DAYS),
    )
    data = GENERATORS[report_type](db, scope, params)
    if data.uses_period:
        run.period_start, run.period_end = params.period_start, now
    if len(data.rows) > MAX_ROWS:
        run.status, run.error = "failed", f"El reporte supera {MAX_ROWS} filas; filtra por sucursal."
    else:
        tenant_name = db.execute(select(Tenant.name).where(Tenant.id == scope.tenant_id)).scalar_one()
        period = (
            f"Periodo: últimos {period_days} día{'s' if period_days != 1 else ''}" if data.uses_period else None
        )
        header = Header(tenant_name, _scope_label(db, scope, site_id), period, now, tz)
        content = render_csv(data, header) if fmt == "csv" else render_html(data, header)
        if len(content) > MAX_BYTES:
            run.status, run.error = "failed", "El archivo supera 10 MB; filtra por sucursal."
        else:
            run.content = content
            run.size_bytes = len(content)
            run.sha256 = hashlib.sha256(content).hexdigest()
            run.row_count = len(data.rows)
            stamp = now.astimezone(tz).strftime("%Y%m%d-%H%M")
            run.file_name = f"{report_type}-{stamp}.{fmt}"
            run.content_type = CONTENT_TYPES[fmt]
            run.summary = "; ".join(f"{k}: {v}" for k, v in data.summary)[:2000]
    db.add(run)
    db.flush()
    return run


# --- Background work (Celery Beat) ------------------------------------------------


def _fail_schedule(db: Session, schedule: ReportSchedule, slot: datetime, now: datetime, reason: str) -> None:
    schedule.enabled = False
    schedule.last_run_at = now
    schedule.last_status = "failed"
    schedule.last_error = reason[:300]
    record_audit(
        db, action="report.schedule_disabled", resource_type="report_schedule", resource_id=schedule.id,
        tenant_id=schedule.tenant_id, actor_type="system", outcome="failure",
        metadata={"reason": reason, "scheduled_for": slot.isoformat()},
    )


def run_due_schedules(db: Session, now: datetime, limit: int = 50) -> int:
    """Generate every due scheduled report once. Runs in platform scope.

    `(schedule_id, scheduled_for)` is unique, so a slot is never generated twice
    even with concurrent workers. Missed slots are not back-filled: only the
    latest one runs and the next run moves past `now`.
    """
    due = db.execute(
        select(ReportSchedule)
        .where(ReportSchedule.enabled.is_(True), ReportSchedule.next_run_at <= now)
        .order_by(ReportSchedule.next_run_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars().all()
    generated = 0
    for schedule in due:
        slot = utc(schedule.next_run_at)
        schedule.next_run_at = schedule_next_run(schedule, now)
        scope = owner_scope(db, schedule.tenant_id, schedule.owner_user_id)
        if isinstance(scope, str) or not scope.can_generate(schedule.report_type) or not scope.site_allowed(
            schedule.site_id
        ):
            reason = scope if isinstance(scope, str) else "El dueño ya no tiene acceso a este reporte."
            _fail_schedule(db, schedule, slot, now, reason)
            continue
        try:
            with db.begin_nested():
                run = generate_run(
                    db, scope, report_type=schedule.report_type, fmt=schedule.format, site_id=schedule.site_id,
                    period_days=SCHEDULE_PERIOD_DAYS[schedule.frequency], tz_name=schedule.timezone, now=now,
                    requested_by=None, schedule=schedule, scheduled_for=slot,
                )
                record_audit(
                    db, action="report.generated", resource_type="report_run", resource_id=run.id,
                    tenant_id=schedule.tenant_id, actor_type="system",
                    metadata={"report_type": run.report_type, "schedule_id": str(schedule.id),
                              "status": run.status},
                )
        except IntegrityError:
            logger.info("Schedule %s slot %s already generated; skipped.", schedule.id, slot)
            continue
        schedule.last_run_at = now
        schedule.last_status = run.status
        schedule.last_error = run.error
        generated += 1
    return generated


def purge_expired_runs(db: Session, now: datetime) -> int:
    result = db.execute(delete(ReportRun).where(ReportRun.expires_at <= now))
    return int(getattr(result, "rowcount", 0) or 0)


def delete_schedule(db: Session, schedule: ReportSchedule) -> None:
    """Keep the generated runs; only unlink them (portable SET NULL)."""
    db.execute(update(ReportRun).where(ReportRun.schedule_id == schedule.id).values(schedule_id=None))
    db.delete(schedule)
