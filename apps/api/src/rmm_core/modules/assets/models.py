"""IT asset lifecycle and warranty notices (Stage 7 S7.4, ADR-0011)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7

CATEGORIES = ("laptop", "desktop", "server", "network", "printer", "monitor", "phone", "peripheral", "other")
STATUSES = ("in_stock", "assigned", "in_repair", "retired")
WARRANTY_STATES = ("none", "ok", "expiring", "expired")
EVENT_KINDS = ("created", "updated", "status_changed", "warranty_expiring", "warranty_expired")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class Asset(Base, TimestampMixin):
    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_assets_id_tenant"),
        UniqueConstraint("tenant_id", "asset_tag", name="uq_assets_tenant_tag"),
        UniqueConstraint("device_id", name="uq_assets_device"),
        UniqueConstraint("network_device_id", name="uq_assets_network_device"),
        CheckConstraint(f"category IN ({_in(CATEGORIES)})", name="ck_assets_category"),
        CheckConstraint(f"status IN ({_in(STATUSES)})", name="ck_assets_status"),
        CheckConstraint(f"warranty_state IN ({_in(WARRANTY_STATES)})", name="ck_assets_warranty_state"),
        CheckConstraint("device_id IS NULL OR network_device_id IS NULL", name="ck_assets_single_link"),
        CheckConstraint("status <> 'assigned' OR assignee_name <> ''", name="ck_assets_assigned_has_assignee"),
        CheckConstraint("purchase_cost IS NULL OR purchase_cost >= 0", name="ck_assets_cost"),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_assets_site_tenant",
            ondelete="RESTRICT",
        ),
        # The migration uses PostgreSQL's column-list form, SET NULL (column),
        # so tenant_id is kept; SQLite (unit tests) has no equivalent.
        ForeignKeyConstraint(
            ["department_id", "tenant_id"], ["departments.id", "departments.tenant_id"],
            name="fk_assets_department_tenant", ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["device_id", "tenant_id"], ["devices.id", "devices.tenant_id"], name="fk_assets_device_tenant",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["network_device_id", "tenant_id"],
            ["network_devices.id", "network_devices.tenant_id"],
            name="fk_assets_network_device_tenant",
            ondelete="SET NULL",
        ),
        Index("ix_assets_tenant_status", "tenant_id", "status"),
        Index("ix_assets_warranty", "warranty_expires_on"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    asset_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="other")
    manufacturer: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    serial_number: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_stock")
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    department_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    network_device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # The person using the asset: usually a client employee without an account.
    assignee_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    assignee_email: Mapped[str] = mapped_column(String(254), nullable=False, default="")
    supplier: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    warranty_expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    warranty_state: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AssetEvent(Base, TimestampMixin):
    """History of an asset: creation, changes, status and warranty notices."""

    __tablename__ = "asset_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["asset_id", "tenant_id"], ["assets.id", "assets.tenant_id"], name="fk_asset_events_asset_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"kind IN ({_in(EVENT_KINDS)})", name="ck_asset_events_kind"),
        Index("ix_asset_events_asset_time", "asset_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
