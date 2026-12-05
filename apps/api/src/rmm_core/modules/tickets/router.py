"""Service Desk API (Stage 7 S7.2): tickets, comments, SLA settings."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.scope import ensure_site_allowed, get_scoped_device
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.models import Alert
from rmm_core.modules.network.models import NetworkDevice
from rmm_core.modules.roles.models import Role
from rmm_core.modules.sites.models import Site
from rmm_core.modules.tickets.models import OPEN_STATUSES, PRIORITIES, STATUSES, Ticket, TicketEvent
from rmm_core.modules.tickets.schemas import (
    AssigneeOut,
    CommentCreate,
    ServiceDeskSettingsIn,
    ServiceDeskSettingsOut,
    TicketCreate,
    TicketDetailOut,
    TicketEventOut,
    TicketOut,
    TicketSummaryOut,
    TicketUpdate,
)
from rmm_core.modules.tickets.service import (
    NewTicket,
    add_event,
    change_priority,
    change_status,
    create_ticket,
    get_settings,
    mark_responded,
    ticket_from_alert,
    utc,
)
from rmm_core.modules.tickets.sla import effective_targets
from rmm_core.modules.users.models import User, UserMembership
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Service Desk"])

# Any row shape: tickets alone or joined with names.
AnySelect = Select
StmtT = TypeVar("StmtT", bound=AnySelect)

# Roles whose members can own tickets.
_ASSIGNABLE_TENANT_ROLES = ("tenant_admin", "technician")
_ASSIGNABLE_PLATFORM_ROLES = ("platform_superadmin", "platform_operator")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _scope(stmt: StmtT, ctx: SecurityContext) -> StmtT:
    """Site-restricted users only see tickets of their sites."""
    if ctx.allowed_site_ids is None:
        return stmt
    return stmt.where(Ticket.site_id.in_(list(ctx.allowed_site_ids)))


def _get_ticket(db: Session, ctx: SecurityContext, ticket_id: uuid.UUID, *, for_update: bool = False) -> Ticket:
    stmt = _scope(select(Ticket).where(Ticket.id == ticket_id, Ticket.tenant_id == ctx.require_tenant_id()), ctx)
    if for_update:
        stmt = stmt.with_for_update()
    ticket = db.execute(stmt).scalar_one_or_none()
    if ticket is None:
        raise NotFoundError("Ticket no encontrado.", code="TICKET_NOT_FOUND")
    return ticket


def _assignable_users(tenant_id: uuid.UUID) -> AnySelect:
    return (
        select(User.id, User.full_name, User.email, Role.code)
        .join(UserMembership, UserMembership.user_id == User.id)
        .join(Role, Role.id == UserMembership.role_id)
        .where(
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            UserMembership.status == "active",
            or_(
                (UserMembership.tenant_id == tenant_id) & Role.code.in_(_ASSIGNABLE_TENANT_ROLES),
                UserMembership.tenant_id.is_(None) & Role.code.in_(_ASSIGNABLE_PLATFORM_ROLES),
            ),
        )
    )


def _ensure_assignable(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if user_id is None:
        return
    if db.execute(_assignable_users(tenant_id).where(User.id == user_id)).first() is None:
        raise DomainError("El usuario no puede recibir tickets de esta empresa.", code="TICKET_ASSIGNEE_INVALID")


def _resolve_subject(db: Session, ctx: SecurityContext, payload: TicketCreate) -> uuid.UUID | None:
    """The ticket's site: from its device or network device, else the given one."""
    tenant_id = ctx.require_tenant_id()
    site_id = payload.site_id
    if payload.device_id is not None:
        device = get_scoped_device(db, ctx, payload.device_id)
        site_id = device.site_id if device.site_id is not None else site_id
    if payload.network_device_id is not None:
        nd = db.execute(
            select(NetworkDevice).where(NetworkDevice.id == payload.network_device_id, NetworkDevice.tenant_id == tenant_id)
        ).scalar_one_or_none()
        if nd is None:
            raise NotFoundError("Dispositivo de red no encontrado.", code="NETWORK_DEVICE_NOT_FOUND")
        site_id = nd.site_id
    if site_id is not None:
        exists = db.execute(
            select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
        ).first()
        if exists is None:
            raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
    if ctx.allowed_site_ids is not None:
        ensure_site_allowed(ctx, site_id)
    return site_id


def _ticket_rows(ctx: SecurityContext) -> AnySelect:
    assignee = aliased(User)
    return _scope(
        select(Ticket, Site.name, Device.hostname, NetworkDevice.name, assignee.full_name)
        .outerjoin(Site, Site.id == Ticket.site_id)
        .outerjoin(Device, Device.id == Ticket.device_id)
        .outerjoin(NetworkDevice, NetworkDevice.id == Ticket.network_device_id)
        .outerjoin(assignee, assignee.id == Ticket.assignee_user_id)
        .where(Ticket.tenant_id == ctx.require_tenant_id()),
        ctx,
    )


def _out(t: Ticket, site: str | None, device: str | None, nd: str | None, assignee: str | None) -> dict[str, Any]:
    return {
        "id": t.id,
        "tenant_id": t.tenant_id,
        "number": t.number,
        "title": t.title,
        "priority": t.priority,
        "status": t.status,
        "source": t.source,
        "requester": t.requester,
        "site_id": t.site_id,
        "site_name": site,
        "device_id": t.device_id,
        "device_name": device,
        "network_device_id": t.network_device_id,
        "network_device_name": nd,
        "alert_id": t.alert_id,
        "assignee_user_id": t.assignee_user_id,
        "assignee_name": assignee,
        "escalated_to_user_id": t.escalated_to_user_id,
        "escalation_level": t.escalation_level,
        "response_due_at": utc(t.response_due_at),
        "resolution_due_at": utc(t.resolution_due_at),
        "first_responded_at": t.first_responded_at and utc(t.first_responded_at),
        "resolved_at": t.resolved_at and utc(t.resolved_at),
        "closed_at": t.closed_at and utc(t.closed_at),
        "sla_paused": t.sla_paused_at is not None,
        "response_breached": t.response_breached,
        "resolution_breached": t.resolution_breached,
        "created_at": utc(t.created_at),
        "updated_at": utc(t.updated_at),
    }


def _commit_detail(db: Session, ctx: SecurityContext, ticket_id: uuid.UUID) -> TicketDetailOut:
    """Read the result inside the transaction, then commit.

    The RLS tenant context is transaction-local (set_config(..., true)): after
    the commit a new read would run without it and find nothing.
    """
    db.flush()
    out = _detail(db, ctx, ticket_id)
    db.commit()
    return out


def _detail(db: Session, ctx: SecurityContext, ticket_id: uuid.UUID) -> TicketDetailOut:
    row = db.execute(_ticket_rows(ctx).where(Ticket.id == ticket_id)).first()
    if row is None:
        raise NotFoundError("Ticket no encontrado.", code="TICKET_NOT_FOUND")
    ticket = row[0]
    author = aliased(User)
    events = db.execute(
        select(TicketEvent, author.full_name)
        .outerjoin(author, author.id == TicketEvent.author_user_id)
        .where(TicketEvent.ticket_id == ticket.id, TicketEvent.tenant_id == ticket.tenant_id)
        .order_by(TicketEvent.created_at, TicketEvent.id)
    ).all()
    alert_status = None
    if ticket.alert_id is not None:
        alert_status = db.execute(select(Alert.status).where(Alert.id == ticket.alert_id)).scalar_one_or_none()
    return TicketDetailOut(
        **_out(*row),
        description=ticket.description,
        alert_status=alert_status,
        events=[
            TicketEventOut(
                id=e.id, kind=e.kind, author_user_id=e.author_user_id, author_name=name,
                body=e.body, data=e.data or {}, created_at=utc(e.created_at),
            )
            for e, name in events
        ],
    )


@router.get("/tickets", response_model=PaginatedResponse[TicketOut])
def list_tickets(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(open|new|in_progress|on_hold|resolved|closed)$"),
    priority: str | None = Query(default=None, pattern="^(low|medium|high|critical)$"),
    assignee: str | None = Query(default=None, max_length=36),
    site_id: uuid.UUID | None = None,
    breached: bool | None = None,
    q: str | None = Query(default=None, max_length=100),
    ctx: SecurityContext = Depends(require_permission("tickets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[TicketOut]:
    stmt = _ticket_rows(ctx)
    if status_filter == "open":
        stmt = stmt.where(Ticket.status.in_(OPEN_STATUSES))
    elif status_filter:
        stmt = stmt.where(Ticket.status == status_filter)
    if priority:
        stmt = stmt.where(Ticket.priority == priority)
    if assignee == "me":
        stmt = stmt.where(Ticket.assignee_user_id == ctx.user_id)
    elif assignee == "none":
        stmt = stmt.where(Ticket.assignee_user_id.is_(None))
    elif assignee:
        try:
            stmt = stmt.where(Ticket.assignee_user_id == uuid.UUID(assignee))
        except ValueError as exc:
            raise DomainError("Filtro de asignado inválido.", code="INVALID_FILTER") from exc
    if site_id is not None:
        stmt = stmt.where(Ticket.site_id == site_id)
    if breached is not None:
        clause = Ticket.response_breached.is_(True) | Ticket.resolution_breached.is_(True)
        stmt = stmt.where(clause if breached else ~clause)
    if q:
        term = q.strip()
        if term.lstrip("#").isdigit():
            stmt = stmt.where(Ticket.number == int(term.lstrip("#")))
        else:
            stmt = stmt.where(Ticket.title.ilike(f"%{term.replace('%', '').replace('_', '')}%"))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    # Open and most urgent first, then newest.
    rows = db.execute(
        stmt.order_by(Ticket.status.in_(OPEN_STATUSES).desc(), Ticket.resolution_due_at, Ticket.number.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return build_paginated([TicketOut(**_out(*r)) for r in rows], total, params)


@router.get("/tickets/summary", response_model=TicketSummaryOut)
def ticket_summary(
    ctx: SecurityContext = Depends(require_permission("tickets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketSummaryOut:
    rows = db.execute(
        _scope(
            select(Ticket.status, Ticket.priority, Ticket.assignee_user_id, Ticket.response_breached,
                   Ticket.resolution_breached)
            .where(Ticket.tenant_id == ctx.require_tenant_id(), Ticket.status.in_(OPEN_STATUSES)),
            ctx,
        )
    ).all()
    by_priority = dict.fromkeys(PRIORITIES, 0)
    by_status = {s: 0 for s in STATUSES if s in OPEN_STATUSES}
    for st, pr, _assignee, _rb, _sb in rows:
        by_priority[pr] += 1
        by_status[st] += 1
    return TicketSummaryOut(
        open=len(rows),
        unassigned=sum(1 for r in rows if r[2] is None),
        breached=sum(1 for r in rows if r[3] or r[4]),
        by_priority=by_priority,
        by_status=by_status,
    )


@router.get("/tickets/assignees", response_model=list[AssigneeOut])
def list_assignees(
    ctx: SecurityContext = Depends(require_permission("tickets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[AssigneeOut]:
    rows = db.execute(_assignable_users(ctx.require_tenant_id()).order_by(User.full_name)).all()
    seen: dict[uuid.UUID, AssigneeOut] = {}
    for uid, name, email, role in rows:
        seen.setdefault(uid, AssigneeOut(user_id=uid, name=name, email=email, role_code=role))
    return list(seen.values())


@router.post("/tickets", response_model=TicketDetailOut, status_code=status.HTTP_201_CREATED)
def create(
    payload: TicketCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tickets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    tenant_id = ctx.require_tenant_id()
    site_id = _resolve_subject(db, ctx, payload)
    _ensure_assignable(db, tenant_id, payload.assignee_user_id)
    ticket = create_ticket(
        db,
        tenant_id,
        NewTicket(
            title=payload.title,
            description=payload.description,
            priority=payload.priority,
            requester=payload.requester.strip(),
            site_id=site_id,
            device_id=payload.device_id,
            network_device_id=payload.network_device_id,
            assignee_user_id=payload.assignee_user_id,
        ),
        actor_id=ctx.user_id,
        now=_now(),
    )
    record_audit(
        db, action="ticket.created", resource_type="ticket", resource_id=ticket.id, tenant_id=tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"number": ticket.number, "priority": ticket.priority},
    )
    return _commit_detail(db, ctx, ticket.id)


@router.post("/tickets/from-alert/{alert_id}", response_model=TicketDetailOut, status_code=status.HTTP_201_CREATED)
def create_from_alert(
    alert_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tickets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    tenant_id = ctx.require_tenant_id()
    alert = db.execute(select(Alert).where(Alert.id == alert_id, Alert.tenant_id == tenant_id)).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Alerta no encontrada.", code="ALERT_NOT_FOUND")
    ticket = ticket_from_alert(db, alert, actor_id=ctx.user_id, now=_now())
    if ctx.allowed_site_ids is not None:
        ensure_site_allowed(ctx, ticket.site_id)
    record_audit(
        db, action="ticket.created_from_alert", resource_type="ticket", resource_id=ticket.id, tenant_id=tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"number": ticket.number, "alert_id": str(alert.id)},
    )
    return _commit_detail(db, ctx, ticket.id)


@router.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
def get_ticket(
    ticket_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("tickets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    return _detail(db, ctx, ticket_id)


@router.patch("/tickets/{ticket_id}", response_model=TicketDetailOut)
def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tickets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    ticket = _get_ticket(db, ctx, ticket_id, for_update=True)
    if ticket.status == "closed":
        raise DomainError("Un ticket cerrado no se puede modificar.", code="TICKET_CLOSED")
    changes = payload.model_dump(exclude_unset=True)
    now = _now()
    details: dict[str, Any] = {}
    for field in ("title", "description", "requester"):
        if field in changes and changes[field] is not None and changes[field] != getattr(ticket, field):
            value = changes[field].strip() if field != "description" else changes[field]
            if field == "title" and not value:
                raise DomainError("El título es obligatorio.", code="VALIDATION_ERROR")
            setattr(ticket, field, value)
            details[field] = True
    if details:
        add_event(db, ticket, "updated", author_user_id=ctx.user_id, data={"fields": sorted(details)})
    if "assignee_user_id" in changes and changes["assignee_user_id"] != ticket.assignee_user_id:
        _ensure_assignable(db, ticket.tenant_id, changes["assignee_user_id"])
        previous = ticket.assignee_user_id
        ticket.assignee_user_id = changes["assignee_user_id"]
        add_event(
            db, ticket, "assigned", author_user_id=ctx.user_id,
            data={"from": previous and str(previous), "to": ticket.assignee_user_id and str(ticket.assignee_user_id)},
        )
        details["assignee"] = True
    if changes.get("priority"):
        before = ticket.priority
        change_priority(db, ticket, changes["priority"], actor_id=ctx.user_id, now=now)
        if before != ticket.priority:
            details["priority"] = ticket.priority
    if changes.get("status"):
        before = ticket.status
        change_status(db, ticket, changes["status"], actor_id=ctx.user_id, now=now)
        if before != ticket.status:
            details["status"] = ticket.status
    if details:
        record_audit(
            db, action="ticket.updated", resource_type="ticket", resource_id=ticket.id, tenant_id=ticket.tenant_id,
            actor_id=ctx.user_id, ip_address=client_ip(request), metadata={"number": ticket.number, **details},
        )
    return _commit_detail(db, ctx, ticket.id)


@router.post("/tickets/{ticket_id}/comments", response_model=TicketDetailOut, status_code=status.HTTP_201_CREATED)
def add_comment(
    ticket_id: uuid.UUID,
    payload: CommentCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tickets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> TicketDetailOut:
    ticket = _get_ticket(db, ctx, ticket_id, for_update=True)
    if ticket.status == "closed":
        raise DomainError("Un ticket cerrado no admite comentarios.", code="TICKET_CLOSED")
    add_event(db, ticket, "internal_note" if payload.internal else "comment", author_user_id=ctx.user_id,
              body=payload.body)
    if not payload.internal:
        # A reply to the requester is the first response.
        mark_responded(ticket, _now())
    ticket.updated_at = _now()
    record_audit(
        db, action="ticket.commented", resource_type="ticket", resource_id=ticket.id, tenant_id=ticket.tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"number": ticket.number, "internal": payload.internal},
    )
    return _commit_detail(db, ctx, ticket.id)


# --- Settings -------------------------------------------------------------------


def _settings_out(settings: Any) -> ServiceDeskSettingsOut:
    return ServiceDeskSettingsOut(
        timezone=settings.timezone,
        workdays=sorted(settings.workdays),
        business_start=settings.business_start,
        business_end=settings.business_end,
        holidays=sorted(settings.holidays or []),
        targets=effective_targets(settings),
        auto_ticket_critical_alerts=settings.auto_ticket_critical_alerts,
        escalation_user_id=settings.escalation_user_id,
    )


@router.get("/service-desk/settings", response_model=ServiceDeskSettingsOut)
def read_settings(
    ctx: SecurityContext = Depends(require_permission("tickets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ServiceDeskSettingsOut:
    settings = get_settings(db, ctx.require_tenant_id())
    db.commit()
    return _settings_out(settings)


@router.put("/service-desk/settings", response_model=ServiceDeskSettingsOut)
def write_settings(
    payload: ServiceDeskSettingsIn,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tickets:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ServiceDeskSettingsOut:
    tenant_id = ctx.require_tenant_id()
    _ensure_assignable(db, tenant_id, payload.escalation_user_id)
    settings = get_settings(db, tenant_id, for_update=True)
    if payload.auto_ticket_critical_alerts and not settings.auto_ticket_critical_alerts:
        settings.auto_ticket_since = _now()
    settings.timezone = payload.timezone
    settings.workdays = sorted(set(payload.workdays))
    settings.business_start = payload.business_start
    settings.business_end = payload.business_end
    settings.holidays = sorted({d.isoformat() for d in payload.holidays})
    settings.targets = {k: v.model_dump() for k, v in payload.targets.items()}
    settings.auto_ticket_critical_alerts = payload.auto_ticket_critical_alerts
    settings.escalation_user_id = payload.escalation_user_id
    record_audit(
        db, action="service_desk.settings_updated", resource_type="service_desk_settings", resource_id=settings.id,
        tenant_id=tenant_id, actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"timezone": payload.timezone, "auto_ticket": payload.auto_ticket_critical_alerts},
    )
    db.commit()
    return _settings_out(settings)
