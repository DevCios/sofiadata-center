"""Network monitoring through an agent probe (Stage 7 S7.1, ADR-0009)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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


class NetworkCredential(Base, TimestampMixin):
    """SNMP credentials of a tenant. Secrets are Fernet-encrypted and never returned."""

    __tablename__ = "network_credentials"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_network_credentials_id_tenant"),
        UniqueConstraint("tenant_id", "name", name="uq_network_credentials_tenant_name"),
        CheckConstraint("snmp_version IN ('v2c', 'v3')", name="ck_network_credentials_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    snmp_version: Mapped[str] = mapped_column(String(8), nullable=False)
    # Non-secret v3 parameters, shown in the console.
    username: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    security_level: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    auth_protocol: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    priv_protocol: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    # JSON with the community (v2c) or the auth/priv passphrases (v3).
    secret_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class NetworkProbe(Base, TimestampMixin):
    """An enrolled device that polls the network devices of its site."""

    __tablename__ = "network_probes"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_network_probes_id_tenant"),
        UniqueConstraint("device_id", name="uq_network_probes_device"),
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_network_probes_device_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"],
            ["sites.id", "sites.tenant_id"],
            name="fk_network_probes_site_tenant",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class NetworkDevice(Base, TimestampMixin):
    """A router, switch, printer, access point or UPS watched by a probe."""

    __tablename__ = "network_devices"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_network_devices_id_tenant"),
        UniqueConstraint("tenant_id", "site_id", "address", name="uq_network_devices_site_address"),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"],
            ["sites.id", "sites.tenant_id"],
            name="fk_network_devices_site_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["credential_id", "tenant_id"],
            ["network_credentials.id", "network_credentials.tenant_id"],
            name="fk_network_devices_credential_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["probe_id", "tenant_id"],
            ["network_probes.id", "network_probes.tenant_id"],
            name="fk_network_devices_probe_tenant",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "kind IN ('router', 'switch', 'firewall', 'access_point', 'printer', 'ups', 'other')",
            name="ck_network_devices_kind",
        ),
        CheckConstraint("poll_interval_seconds BETWEEN 30 AND 3600", name="ck_network_devices_interval"),
        CheckConstraint("status IN ('unknown', 'up', 'down')", name="ck_network_devices_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    credential_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    probe_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    poll_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Latest state reported by the probe.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    sys_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sys_descr: Mapped[str] = mapped_column(Text, nullable=False, default="")
    uptime_seconds: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    interfaces: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    supplies: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    ups: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class NetworkSample(Base):
    """One poll result, kept for availability history (detail lives on the device)."""

    __tablename__ = "network_samples"
    __table_args__ = (
        ForeignKeyConstraint(
            ["network_device_id", "tenant_id"],
            ["network_devices.id", "network_devices.tenant_id"],
            name="fk_network_samples_device_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_network_samples_device_time", "network_device_id", "collected_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    network_device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    probe_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reachable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    snmp_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    interfaces_up: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    interfaces_down: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_errors: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    out_errors: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
