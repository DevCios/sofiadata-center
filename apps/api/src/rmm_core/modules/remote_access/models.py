from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, JSONBVariant, TimestampMixin
from rmm_core.shared.ids import uuid7


class RemoteAccessPolicy(Base, TimestampMixin):
    __tablename__ = "remote_access_policies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
        index=True,
    )
    require_user_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_unattended_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_modes: Mapped[list[str]] = mapped_column(
        JSONBVariant, nullable=False, default=lambda: ["desktop", "terminal", "files"]
    )
    max_session_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)


class RemoteSession(Base, TimestampMixin):
    __tablename__ = "remote_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_remote_sessions_device_tenant",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    technician_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="meshcentral")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="desktop")
    access_type: Mapped[str] = mapped_column(String(24), nullable=False, default="attended")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="awaiting_consent", index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    consent_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    consent_granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_session_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    launch_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_configured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
