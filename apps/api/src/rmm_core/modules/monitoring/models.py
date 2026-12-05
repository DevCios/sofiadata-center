from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7


class DeviceInventory(Base, TimestampMixin):
    __tablename__ = "device_inventories"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_inventories_device_tenant",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True, index=True)
    hardware: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    software: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    services: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    processes: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    windows_events: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeviceMetricSample(Base):
    __tablename__ = "device_metrics"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_metrics_device_tenant",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="agent_native")
    cpu_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ram_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    disk_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    net_rx_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    net_tx_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    process_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    service_down_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    critical_events_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_metrics: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class Alert(Base, TimestampMixin):
    __tablename__ = "alerts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_alerts_device_tenant",
            ondelete="CASCADE",
        ),
        # S7.1: an alert belongs to an enrolled device or to a network device, never both.
        ForeignKeyConstraint(
            ["network_device_id", "tenant_id"],
            ["network_devices.id", "network_devices.tenant_id"],
            name="fk_alerts_network_device_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(device_id IS NULL) <> (network_device_id IS NULL)",
            name="ck_alerts_single_subject",
        ),
        # S7.2: tickets reference alerts with a tenant-checked composite key.
        UniqueConstraint("id", "tenant_id", name="uq_alerts_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    network_device_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="warning")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    acknowledged_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
