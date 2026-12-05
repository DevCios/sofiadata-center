"""Ticket lifecycle, SLA sweep and alert-to-ticket automation (Stage 7 S7.2)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.devices.models import Device
from rmm_core.modules.monitoring.models import Alert
from rmm_core.modules.network.models import NetworkDevice
from rmm_core.modules.tickets.models import OPEN_STATUSES, ServiceDeskSettings, Ticket, TicketEvent
from rmm_core.modules.tickets.sla import deadlines, shift_after_pause
from rmm_core.shared.errors import ConflictError, DomainError

logger = logging.getLogger(__name__)

# Allowed status changes. "closed" is final; "resolved" can be reopened.
TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"in_progress", "on_hold", "resolved"}),
    "in_progress": frozenset({"on_hold", "resolved"}),
    "on_hold": frozenset({"in_progress", "resolved"}),
    "resolved": frozenset({"in_progress", "closed"}),
    "closed": frozenset(),
}


def utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; everything stored is UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def get_settings(db: Session, tenant_id: uuid.UUID, *, for_update: bool = False) -> ServiceDeskSettings:
    stmt = select(ServiceDeskSettings).where(ServiceDeskSettings.tenant_id == tenant_id)
    if for_update:
        stmt = stmt.with_for_update()
    settings = db.execute(stmt).scalar_one_or_none()
    if settings is None:
        settings = ServiceDeskSettings(
            tenant_id=tenant_id,
            timezone="America/Lima",
            workdays=[0, 1, 2, 3, 4],
            business_start="08:00",
            business_end="18:00",
            holidays=[],
            targets={},
            auto_ticket_critical_alerts=False,
            next_ticket_number=1,
        )
        db.add(settings)
        db.flush()
    return settings


def add_event(
    db: Session,
    ticket: Ticket,
    kind: str,
    *,
    author_user_id: uuid.UUID | None = None,
    body: str = "",
    data: dict[str, Any] | None = None,
) -> TicketEvent:
    event = TicketEvent(
        tenant_id=ticket.tenant_id,
        ticket_id=ticket.id,
        kind=kind,
        author_user_id=author_user_id,
        body=body,
        data=data or {},
    )
    db.add(event)
    return event


@dataclass
class NewTicket:
    title: str
    description: str = ""
    priority: str = "medium"
    requester: str = ""
    site_id: uuid.UUID | None = None
    device_id: uuid.UUID | None = None
    network_device_id: uuid.UUID | None = None
    alert_id: uuid.UUID | None = None
    assignee_user_id: uuid.UUID | None = None
    source: str = "manual"


def create_ticket(
    db: Session, tenant_id: uuid.UUID, new: NewTicket, *, actor_id: uuid.UUID | None, now: datetime
) -> Ticket:
    # The row lock serialises numbering per tenant (no-op on SQLite).
    settings = get_settings(db, tenant_id, for_update=True)
    number = settings.next_ticket_number
    settings.next_ticket_number = number + 1
    response_due, resolution_due = deadlines(settings, new.priority, now)
    ticket = Ticket(
        tenant_id=tenant_id,
        number=number,
        title=new.title,
        description=new.description,
        priority=new.priority,
        status="new",
        source=new.source,
        requester=new.requester,
        site_id=new.site_id,
        device_id=new.device_id,
        network_device_id=new.network_device_id,
        alert_id=new.alert_id,
        assignee_user_id=new.assignee_user_id,
        created_by_user_id=actor_id,
        escalation_level=0,
        response_due_at=response_due,
        resolution_due_at=resolution_due,
        response_breached=False,
        resolution_breached=False,
    )
    db.add(ticket)
    db.flush()
    add_event(db, ticket, "created", author_user_id=actor_id, data={"source": new.source, "priority": new.priority})
    if new.assignee_user_id:
        add_event(db, ticket, "assigned", author_user_id=actor_id, data={"to": str(new.assignee_user_id)})
    return ticket


def mark_responded(ticket: Ticket, now: datetime) -> None:
    if ticket.first_responded_at is None:
        ticket.first_responded_at = now


def change_status(
    db: Session, ticket: Ticket, new_status: str, *, actor_id: uuid.UUID | None, now: datetime
) -> None:
    old = ticket.status
    if new_status == old:
        return
    if new_status not in TRANSITIONS[old]:
        raise DomainError(f"No se puede pasar de '{old}' a '{new_status}'.", code="TICKET_INVALID_TRANSITION")
    settings = get_settings(db, ticket.tenant_id)
    if old == "on_hold" and ticket.sla_paused_at is not None:
        shift_after_pause(settings, ticket, utc(ticket.sla_paused_at), now)
        ticket.sla_paused_at = None
    if new_status == "on_hold":
        ticket.sla_paused_at = now
    if new_status in ("in_progress", "on_hold", "resolved"):
        # Working on, pausing or resolving a ticket counts as the first response.
        mark_responded(ticket, now)
    if new_status == "resolved":
        ticket.resolved_at = now
    if old == "resolved" and new_status == "in_progress":
        ticket.resolved_at = None
    if new_status == "closed":
        ticket.closed_at = now
    ticket.status = new_status
    add_event(db, ticket, "status_changed", author_user_id=actor_id, data={"from": old, "to": new_status})


def change_priority(
    db: Session, ticket: Ticket, priority: str, *, actor_id: uuid.UUID | None, now: datetime
) -> None:
    """Deadlines are recomputed from the opening time with the new targets.

    Breach flags already raised stay (they are history); time spent on hold
    before the change is not credited again (KNOWN_ISSUES S7-007).
    """
    old = ticket.priority
    if priority == old:
        return
    settings = get_settings(db, ticket.tenant_id)
    ticket.priority = priority
    ticket.response_due_at, ticket.resolution_due_at = deadlines(settings, priority, utc(ticket.created_at))
    if ticket.sla_paused_at is not None:
        # Still on hold: count the pause from now on with the new deadlines.
        ticket.sla_paused_at = now
    add_event(db, ticket, "priority_changed", author_user_id=actor_id, data={"from": old, "to": priority})


# --- Background work (Celery Beat) -----------------------------------------------


def sla_sweep(db: Session, now: datetime) -> int:
    """Flag missed deadlines and escalate. Runs in platform scope; idempotent."""
    active = (
        select(Ticket)
        .where(Ticket.status.in_(("new", "in_progress")))
        .where(
            ((Ticket.first_responded_at.is_(None)) & (Ticket.response_breached.is_(False))
             & (Ticket.response_due_at <= now))
            | ((Ticket.resolution_breached.is_(False)) & (Ticket.resolution_due_at <= now))
        )
        .with_for_update(skip_locked=True)
    )
    changed = 0
    settings_cache: dict[uuid.UUID, ServiceDeskSettings] = {}
    for ticket in db.execute(active).scalars():
        breaches = []
        if ticket.first_responded_at is None and not ticket.response_breached and utc(ticket.response_due_at) <= now:
            ticket.response_breached = True
            breaches.append("response")
        if not ticket.resolution_breached and utc(ticket.resolution_due_at) <= now:
            ticket.resolution_breached = True
            breaches.append("resolution")
        if not breaches:
            continue
        changed += 1
        for target in breaches:
            ticket.escalation_level += 1
            add_event(db, ticket, "sla_breached", data={"target": target, "level": ticket.escalation_level})
        settings = settings_cache.get(ticket.tenant_id)
        if settings is None:
            settings = settings_cache[ticket.tenant_id] = get_settings(db, ticket.tenant_id)
        if settings.escalation_user_id and ticket.escalated_to_user_id is None:
            ticket.escalated_to_user_id = settings.escalation_user_id
            add_event(db, ticket, "escalated", data={"to": str(settings.escalation_user_id)})
        record_audit(
            db,
            action="ticket.sla_breached",
            resource_type="ticket",
            resource_id=ticket.id,
            tenant_id=ticket.tenant_id,
            actor_type="system",
            metadata={"number": ticket.number, "targets": breaches, "level": ticket.escalation_level},
        )
    return changed


def alert_subject(db: Session, alert: Alert) -> tuple[uuid.UUID | None, uuid.UUID | None, uuid.UUID | None]:
    """(site_id, device_id, network_device_id) of an alert."""
    if alert.device_id is not None:
        site = db.execute(select(Device.site_id).where(Device.id == alert.device_id)).scalar_one_or_none()
        return site, alert.device_id, None
    if alert.network_device_id is not None:
        site = db.execute(
            select(NetworkDevice.site_id).where(NetworkDevice.id == alert.network_device_id)
        ).scalar_one_or_none()
        return site, None, alert.network_device_id
    return None, None, None


def ticket_from_alert(
    db: Session, alert: Alert, *, actor_id: uuid.UUID | None, now: datetime, priority: str | None = None
) -> Ticket:
    if db.execute(select(Ticket.id).where(Ticket.alert_id == alert.id)).first() is not None:
        raise ConflictError("La alerta ya tiene un ticket.", code="ALERT_ALREADY_TICKETED")
    site_id, device_id, network_device_id = alert_subject(db, alert)
    return create_ticket(
        db,
        alert.tenant_id,
        NewTicket(
            title=alert.title[:200],
            description=alert.message,
            priority=priority or ("critical" if alert.severity == "critical" else "high"),
            site_id=site_id,
            device_id=device_id,
            network_device_id=network_device_id,
            alert_id=alert.id,
            source="alert",
        ),
        actor_id=actor_id,
        now=now,
    )


def auto_tickets_for_alerts(db: Session, now: datetime, limit: int = 200) -> int:
    """Open a ticket for each new critical alert of tenants that enabled it."""
    rows = db.execute(
        select(Alert)
        .join(ServiceDeskSettings, ServiceDeskSettings.tenant_id == Alert.tenant_id)
        .where(
            ServiceDeskSettings.auto_ticket_critical_alerts.is_(True),
            ServiceDeskSettings.auto_ticket_since.is_not(None),
            Alert.created_at >= ServiceDeskSettings.auto_ticket_since,
            Alert.severity == "critical",
            Alert.status == "open",
            ~exists().where(Ticket.alert_id == Alert.id),
        )
        .order_by(Alert.created_at)
        .limit(limit)
    ).scalars().all()
    created = 0
    for alert in rows:
        try:
            with db.begin_nested():
                ticket = ticket_from_alert(db, alert, actor_id=None, now=now)
                record_audit(
                    db,
                    action="ticket.created_from_alert",
                    resource_type="ticket",
                    resource_id=ticket.id,
                    tenant_id=ticket.tenant_id,
                    actor_type="system",
                    metadata={"number": ticket.number, "alert_id": str(alert.id)},
                )
            created += 1
        except (ConflictError, IntegrityError):
            logger.info("Alert %s already has a ticket; skipped.", alert.id)
    return created


def is_open(ticket: Ticket) -> bool:
    return ticket.status in OPEN_STATUSES
