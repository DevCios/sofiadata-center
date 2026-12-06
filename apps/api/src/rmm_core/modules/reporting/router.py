"""Reports API (Stage 7 S7.3, ADR-0010)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.reporting.models import ReportRun, ReportSchedule
from rmm_core.modules.reporting.schemas import (
    ReportRunCreate,
    ReportRunOut,
    ReportScheduleIn,
    ReportScheduleOut,
)
from rmm_core.modules.reporting.scope import SOURCE_PERMISSION, scope_from_context
from rmm_core.modules.reporting.service import (
    ReportError,
    delete_schedule,
    generate_run,
    schedule_next_run,
    utc,
)
from rmm_core.modules.sites.models import Site
from rmm_core.modules.users.models import User
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, ConflictError, DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Reports"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _readable_types(ctx: SecurityContext) -> list[str]:
    return [t for t, perm in SOURCE_PERMISSION.items() if ctx.has_permission(perm)]


def _run_visible(ctx: SecurityContext, run: ReportRun) -> bool:
    """Type permission, and a restricted user only sees runs within their sites."""
    if not ctx.has_permission(SOURCE_PERMISSION[run.report_type]):
        return False
    if ctx.allowed_site_ids is None:
        return True
    if not run.scope_site_ids:
        return False
    allowed = {str(s) for s in ctx.allowed_site_ids}
    return set(run.scope_site_ids) <= allowed


def _site_in_tenant(db: Session, tenant_id: uuid.UUID, site_id: uuid.UUID | None) -> None:
    if site_id is None:
        return
    found = db.execute(
        select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).first()
    if found is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")


# --- Runs -------------------------------------------------------------------------


def _runs_query(tenant_id: uuid.UUID) -> Any:
    requester = aliased(User)
    return (
        select(ReportRun, ReportSchedule.name, requester.full_name)
        .outerjoin(ReportSchedule, ReportSchedule.id == ReportRun.schedule_id)
        .outerjoin(requester, requester.id == ReportRun.requested_by_user_id)
        .where(ReportRun.tenant_id == tenant_id)
    )


def _run_out(db: Session, run: ReportRun, schedule_name: str | None, requester: str | None) -> ReportRunOut:
    site_id = run.params.get("site_id")
    site_uuid = uuid.UUID(site_id) if site_id else None
    site_name = (
        db.execute(select(Site.name).where(Site.id == site_uuid)).scalar_one_or_none() if site_uuid else None
    )
    return ReportRunOut(
        id=run.id,
        schedule_id=run.schedule_id,
        schedule_name=schedule_name,
        report_type=run.report_type,
        format=run.format,
        title=run.title,
        site_id=site_uuid,
        site_name=site_name,
        period_days=run.params.get("period_days") if run.period_start else None,
        status=run.status,
        error=run.error,
        period_start=run.period_start and utc(run.period_start),
        period_end=run.period_end and utc(run.period_end),
        file_name=run.file_name,
        size_bytes=run.size_bytes,
        sha256=run.sha256,
        row_count=run.row_count,
        summary=run.summary,
        requested_by_name=requester,
        created_at=utc(run.created_at),
        expires_at=utc(run.expires_at),
    )


def _get_run(db: Session, ctx: SecurityContext, run_id: uuid.UUID) -> tuple[ReportRun, str | None, str | None]:
    row = db.execute(_runs_query(ctx.require_tenant_id()).where(ReportRun.id == run_id)).first()
    if row is None or not _run_visible(ctx, row[0]):
        raise NotFoundError("Reporte no encontrado.", code="REPORT_NOT_FOUND")
    return row[0], row[1], row[2]


@router.get("/reports/runs", response_model=PaginatedResponse[ReportRunOut])
def list_runs(
    params: PageParams = Depends(),
    report_type: str | None = Query(default=None, pattern="^(availability|patch_compliance|inventory|tickets_sla)$"),
    ctx: SecurityContext = Depends(require_permission("reports:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ReportRunOut]:
    types = [t for t in _readable_types(ctx) if report_type in (None, t)]
    stmt = _runs_query(ctx.require_tenant_id()).where(ReportRun.report_type.in_(types))
    order = (ReportRun.created_at.desc(), ReportRun.id.desc())
    if ctx.allowed_site_ids is None:
        total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
        rows = db.execute(stmt.order_by(*order).offset(params.offset).limit(params.page_size)).all()
    else:
        # Site subsets are checked in Python (bounded by the 90-day retention).
        visible = [r for r in db.execute(stmt.order_by(*order)).all() if _run_visible(ctx, r[0])]
        total = len(visible)
        rows = visible[params.offset : params.offset + params.page_size]
    return build_paginated([_run_out(db, *r) for r in rows], total, params)


@router.post("/reports/runs", response_model=ReportRunOut, status_code=status.HTTP_201_CREATED)
def create_run(
    payload: ReportRunCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ReportRunOut:
    tenant_id = ctx.require_tenant_id()
    _site_in_tenant(db, tenant_id, payload.site_id)
    scope = scope_from_context(ctx)
    if not scope.can_generate(payload.report_type):
        raise AuthorizationError(
            f"Permiso requerido insuficiente: {SOURCE_PERMISSION[payload.report_type]}.",
            code="INSUFFICIENT_PERMISSIONS",
        )
    if not scope.site_allowed(payload.site_id):
        raise AuthorizationError("La sucursal está fuera de tu alcance.", code="SITE_ACCESS_DENIED")
    try:
        run = generate_run(
            db, scope, report_type=payload.report_type, fmt=payload.format, site_id=payload.site_id,
            period_days=payload.period_days, tz_name=payload.timezone, now=_now(), requested_by=ctx.user_id,
        )
    except ReportError as exc:
        raise DomainError(str(exc), code="REPORT_INVALID") from exc
    record_audit(
        db, action="report.generated", resource_type="report_run", resource_id=run.id, tenant_id=tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"report_type": run.report_type, "format": run.format, "status": run.status},
    )
    db.flush()
    # The RLS context is transaction-local: read the result before committing.
    out = _run_out(db, *_get_run(db, ctx, run.id))
    db.commit()
    return out


@router.get("/reports/runs/{run_id}/download")
def download_run(
    run_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> Response:
    run, _, _ = _get_run(db, ctx, run_id)
    if run.status != "completed" or run.content is None:
        raise ConflictError("Este reporte no tiene archivo (falló al generarse).", code="REPORT_NOT_AVAILABLE")
    content, file_name, content_type, digest = run.content, run.file_name, run.content_type, run.sha256
    record_audit(
        db, action="report.downloaded", resource_type="report_run", resource_id=run.id, tenant_id=run.tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request), metadata={"report_type": run.report_type},
    )
    db.commit()
    return Response(
        content=content,
        media_type=content_type,
        headers={
            # Always a download: the HTML is never rendered on the API origin.
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "X-Report-SHA256": digest,
        },
    )


@router.delete("/reports/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(
    run_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> Response:
    run, _, _ = _get_run(db, ctx, run_id)
    record_audit(
        db, action="report.deleted", resource_type="report_run", resource_id=run.id, tenant_id=run.tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request), metadata={"report_type": run.report_type},
    )
    db.delete(run)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Schedules --------------------------------------------------------------------


def _schedule_rows(ctx: SecurityContext) -> Any:
    owner = aliased(User)
    stmt = (
        select(ReportSchedule, Site.name, owner.full_name)
        .outerjoin(Site, Site.id == ReportSchedule.site_id)
        .outerjoin(owner, owner.id == ReportSchedule.owner_user_id)
        .where(
            ReportSchedule.tenant_id == ctx.require_tenant_id(),
            ReportSchedule.report_type.in_(_readable_types(ctx)),
        )
    )
    if ctx.allowed_site_ids is not None:
        stmt = stmt.where(ReportSchedule.site_id.in_(list(ctx.allowed_site_ids)))
    return stmt


def _schedule_out(s: ReportSchedule, site_name: str | None, owner_name: str | None) -> ReportScheduleOut:
    return ReportScheduleOut(
        id=s.id, name=s.name, report_type=s.report_type, format=s.format, site_id=s.site_id, site_name=site_name,
        frequency=s.frequency, hour=s.hour, weekday=s.weekday, day_of_month=s.day_of_month, timezone=s.timezone,
        enabled=s.enabled, owner_user_id=s.owner_user_id, owner_name=owner_name, next_run_at=utc(s.next_run_at),
        last_run_at=s.last_run_at and utc(s.last_run_at), last_status=s.last_status, last_error=s.last_error,
    )


def _get_schedule(db: Session, ctx: SecurityContext, schedule_id: uuid.UUID) -> ReportSchedule:
    row = db.execute(_schedule_rows(ctx).where(ReportSchedule.id == schedule_id)).first()
    if row is None:
        raise NotFoundError("Programación no encontrada.", code="REPORT_SCHEDULE_NOT_FOUND")
    schedule: ReportSchedule = row[0]
    return schedule


def _commit_schedule(db: Session, ctx: SecurityContext, schedule_id: uuid.UUID) -> ReportScheduleOut:
    db.flush()
    row = db.execute(_schedule_rows(ctx).where(ReportSchedule.id == schedule_id)).one()
    out = _schedule_out(*row)
    db.commit()
    return out


def _check_schedule(db: Session, ctx: SecurityContext, payload: ReportScheduleIn) -> None:
    _site_in_tenant(db, ctx.require_tenant_id(), payload.site_id)
    scope = scope_from_context(ctx)
    if not scope.can_generate(payload.report_type):
        raise AuthorizationError(
            f"Permiso requerido insuficiente: {SOURCE_PERMISSION[payload.report_type]}.",
            code="INSUFFICIENT_PERMISSIONS",
        )
    if ctx.allowed_site_ids is not None and payload.site_id is None:
        # Restricted users list schedules by site, so theirs must name one.
        raise DomainError("Selecciona una de tus sucursales.", code="SITE_REQUIRED")
    if not scope.site_allowed(payload.site_id):
        raise AuthorizationError("La sucursal está fuera de tu alcance.", code="SITE_ACCESS_DENIED")


def _apply(schedule: ReportSchedule, payload: ReportScheduleIn, ctx: SecurityContext, now: datetime) -> None:
    for field in ("name", "report_type", "format", "site_id", "frequency", "hour", "weekday", "day_of_month",
                  "timezone", "enabled"):
        setattr(schedule, field, getattr(payload, field))
    # Whoever saves the schedule owns it: it runs with their scope (ADR-0010).
    schedule.owner_user_id = ctx.user_id
    schedule.next_run_at = schedule_next_run(schedule, now)
    if payload.enabled:
        schedule.last_error = None


@router.get("/reports/schedules", response_model=list[ReportScheduleOut])
def list_schedules(
    ctx: SecurityContext = Depends(require_permission("reports:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[ReportScheduleOut]:
    rows = db.execute(_schedule_rows(ctx).order_by(ReportSchedule.name)).all()
    return [_schedule_out(*r) for r in rows]


@router.post("/reports/schedules", response_model=ReportScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(
    payload: ReportScheduleIn,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ReportScheduleOut:
    _check_schedule(db, ctx, payload)
    schedule = ReportSchedule(tenant_id=ctx.require_tenant_id())
    _apply(schedule, payload, ctx, _now())
    db.add(schedule)
    db.flush()
    record_audit(
        db, action="report.schedule_created", resource_type="report_schedule", resource_id=schedule.id,
        tenant_id=schedule.tenant_id, actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"report_type": schedule.report_type, "frequency": schedule.frequency},
    )
    return _commit_schedule(db, ctx, schedule.id)


@router.put("/reports/schedules/{schedule_id}", response_model=ReportScheduleOut)
def update_schedule(
    schedule_id: uuid.UUID,
    payload: ReportScheduleIn,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ReportScheduleOut:
    schedule = _get_schedule(db, ctx, schedule_id)
    _check_schedule(db, ctx, payload)
    _apply(schedule, payload, ctx, _now())
    record_audit(
        db, action="report.schedule_updated", resource_type="report_schedule", resource_id=schedule.id,
        tenant_id=schedule.tenant_id, actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"report_type": schedule.report_type, "enabled": schedule.enabled},
    )
    return _commit_schedule(db, ctx, schedule.id)


@router.delete("/reports/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_schedule(
    schedule_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("reports:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> Response:
    schedule = _get_schedule(db, ctx, schedule_id)
    record_audit(
        db, action="report.schedule_deleted", resource_type="report_schedule", resource_id=schedule.id,
        tenant_id=schedule.tenant_id, actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"report_type": schedule.report_type},
    )
    delete_schedule(db, schedule)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
