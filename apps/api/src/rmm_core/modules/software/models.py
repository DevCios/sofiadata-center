from __future__ import annotations

import uuid
from datetime import datetime, time
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7


class DevicePatchState(Base, TimestampMixin):
    """Latest Windows Update scan reported by a device's agent (one row per device)."""

    __tablename__ = "device_patch_states"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_patch_states_device_tenant",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True)
    pending: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    installed: Mapped[list[dict[str, Any]]] = mapped_column(JSONBVariant, nullable=False, default=list)
    pending_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reboot_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SoftwareCatalogItem(Base, TimestampMixin):
    """A WinGet package a tenant has approved for deployment (S6.2)."""

    __tablename__ = "software_catalog_items"
    __table_args__ = (UniqueConstraint("tenant_id", "package_id", name="uq_software_catalog_tenant_package"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    package_id: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    # Optional version every install of this item is pinned to.
    pinned_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class SoftwareDeployment(Base, TimestampMixin):
    """An install/upgrade/uninstall of a catalog item, executed as a typed automation job.

    Per-device progress lives in the job's runs; package and version are copied here
    so the deployment keeps describing what was sent even if the catalog changes.
    """

    __tablename__ = "software_deployments"
    __table_args__ = (
        CheckConstraint("operation IN ('install', 'upgrade', 'uninstall')", name="ck_software_deployments_operation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("software_catalog_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("automation_jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    package_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class MaintenanceWindow(Base, TimestampMixin):
    """Weekly period in which patches may be installed and devices rebooted (S6.3)."""

    __tablename__ = "maintenance_windows"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_maintenance_windows_tenant_name"),
        CheckConstraint(
            "duration_minutes BETWEEN 30 AND 720", name="ck_maintenance_windows_duration"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # IANA zone of the devices it applies to, e.g. America/Lima.
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    # ISO weekdays of the local start time (0 = Monday).
    days_of_week: Mapped[list[int]] = mapped_column(JSONBVariant, nullable=False, default=list)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class PatchDeployment(Base, TimestampMixin):
    """Approval of Windows updates (by KB and/or classification) for a set of devices.

    Executed as a typed `patch` automation job; the window is copied into the job
    so dispatch keeps the schedule that was approved.
    """

    __tablename__ = "patch_deployments"
    __table_args__ = (
        CheckConstraint("reboot_policy IN ('never', 'if_required')", name="ck_patch_deployments_reboot"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("automation_jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    kbs: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    classifications: Mapped[list[str]] = mapped_column(JSONBVariant, nullable=False, default=list)
    reboot_policy: Mapped[str] = mapped_column(String(16), nullable=False, default="never")
    maintenance_window_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("maintenance_windows.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sites.id", ondelete="SET NULL"), nullable=True
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
