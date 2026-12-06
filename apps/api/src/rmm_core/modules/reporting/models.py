"""Reports: schedules and generated runs (Stage 7 S7.3, ADR-0010)."""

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
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7

REPORT_TYPES = ("availability", "patch_compliance", "inventory", "tickets_sla")
FORMATS = ("csv", "html")
FREQUENCIES = ("daily", "weekly", "monthly")
RUN_STATUSES = ("completed", "failed")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class ReportSchedule(Base, TimestampMixin):
    """A report generated periodically with the scope of its owner."""

    __tablename__ = "report_schedules"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_report_schedules_id_tenant"),
        CheckConstraint(f"report_type IN ({_in(REPORT_TYPES)})", name="ck_report_schedules_type"),
        CheckConstraint(f"format IN ({_in(FORMATS)})", name="ck_report_schedules_format"),
        CheckConstraint(f"frequency IN ({_in(FREQUENCIES)})", name="ck_report_schedules_frequency"),
        CheckConstraint("hour BETWEEN 0 AND 23", name="ck_report_schedules_hour"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_report_schedules_weekday"),
        CheckConstraint("day_of_month BETWEEN 1 AND 28", name="ck_report_schedules_day"),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_report_schedules_site_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_report_schedules_due", "enabled", "next_run_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    format: Mapped[str] = mapped_column(String(8), nullable=False, default="html")
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    hour: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    day_of_month: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Lima")
    # The schedule runs with this user's scope, recomputed on every run.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class ReportRun(Base, TimestampMixin):
    """One generated report file (on demand or scheduled)."""

    __tablename__ = "report_runs"
    __table_args__ = (
        UniqueConstraint("schedule_id", "scheduled_for", name="uq_report_runs_schedule_slot"),
        CheckConstraint(f"report_type IN ({_in(REPORT_TYPES)})", name="ck_report_runs_type"),
        CheckConstraint(f"format IN ({_in(FORMATS)})", name="ck_report_runs_format"),
        CheckConstraint(f"status IN ({_in(RUN_STATUSES)})", name="ck_report_runs_status"),
        ForeignKeyConstraint(
            ["schedule_id", "tenant_id"],
            ["report_schedules.id", "report_schedules.tenant_id"],
            name="fk_report_runs_schedule_tenant",
            ondelete="SET NULL",
        ),
        Index("ix_report_runs_tenant_created", "tenant_id", "created_at"),
        Index("ix_report_runs_expires", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    format: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # {"site_id": ..., "period_days": ..., "timezone": ...}
    params: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    # Sites the content was limited to; None = the whole tenant (ADR-0010).
    scope_site_ids: Mapped[list[str] | None] = mapped_column(JSONBVariant, nullable=True)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    content_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
