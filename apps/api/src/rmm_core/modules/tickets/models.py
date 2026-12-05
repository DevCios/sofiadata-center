"""Service Desk: tickets, their history and per-tenant SLA settings (Stage 7 S7.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7

PRIORITIES = ("low", "medium", "high", "critical")
STATUSES = ("new", "in_progress", "on_hold", "resolved", "closed")
OPEN_STATUSES = ("new", "in_progress", "on_hold")
EVENT_KINDS = (
    "created",
    "comment",
    "internal_note",
    "status_changed",
    "assigned",
    "priority_changed",
    "updated",
    "sla_breached",
    "escalated",
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class ServiceDeskSettings(Base, TimestampMixin):
    """One row per tenant: business calendar, SLA targets and automation."""

    __tablename__ = "service_desk_settings"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_service_desk_settings_tenant"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Lima")
    workdays: Mapped[list[int]] = mapped_column(JSONBVariant, nullable=False, default=lambda: [0, 1, 2, 3, 4])
    business_start: Mapped[str] = mapped_column(String(5), nullable=False, default="08:00")
    business_end: Mapped[str] = mapped_column(String(5), nullable=False, default="18:00")
    holidays: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    # {"critical": {"response_minutes": 30, "resolution_minutes": 240, "calendar": "24x7"}, ...}
    targets: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    auto_ticket_critical_alerts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Only alerts raised after automation was switched on open tickets.
    auto_ticket_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalation_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    next_ticket_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Ticket(Base, TimestampMixin):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_tickets_id_tenant"),
        UniqueConstraint("tenant_id", "number", name="uq_tickets_tenant_number"),
        UniqueConstraint("alert_id", name="uq_tickets_alert"),
        CheckConstraint(f"priority IN ({_in(PRIORITIES)})", name="ck_tickets_priority"),
        CheckConstraint(f"status IN ({_in(STATUSES)})", name="ck_tickets_status"),
        CheckConstraint("source IN ('manual', 'alert')", name="ck_tickets_source"),
        CheckConstraint("device_id IS NULL OR network_device_id IS NULL", name="ck_tickets_single_subject"),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_tickets_site_tenant",
            ondelete="RESTRICT",
        ),
        # The migration uses PostgreSQL's column-list form, SET NULL (device_id),
        # so tenant_id is kept; SQLite (unit tests) has no equivalent.
        ForeignKeyConstraint(
            ["device_id", "tenant_id"], ["devices.id", "devices.tenant_id"], name="fk_tickets_device_tenant",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["network_device_id", "tenant_id"],
            ["network_devices.id", "network_devices.tenant_id"],
            name="fk_tickets_network_device_tenant",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["alert_id", "tenant_id"], ["alerts.id", "alerts.tenant_id"], name="fk_tickets_alert_tenant",
            ondelete="SET NULL",
        ),
        Index("ix_tickets_tenant_status", "tenant_id", "status"),
        Index("ix_tickets_open_deadlines", "status", "resolution_due_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new")
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    requester: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    network_device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    escalated_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    escalation_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    response_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolution_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    first_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # While on hold the SLA clock stops; on resume the deadlines move forward.
    sla_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_breached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolution_breached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TicketEvent(Base, TimestampMixin):
    """Comments, internal notes and every change of a ticket."""

    __tablename__ = "ticket_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ticket_id", "tenant_id"], ["tickets.id", "tickets.tenant_id"], name="fk_ticket_events_ticket_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"kind IN ({_in(EVENT_KINDS)})", name="ck_ticket_events_kind"),
        Index("ix_ticket_events_ticket_time", "ticket_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
