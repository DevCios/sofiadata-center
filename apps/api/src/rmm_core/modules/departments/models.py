from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rmm_core.shared.db import Base, TimestampMixin
from rmm_core.shared.ids import uuid7


class Department(Base, TimestampMixin):
    __tablename__ = "departments"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'inactive')", name="ck_departments_status"),
        UniqueConstraint("id", "tenant_id", name="uq_departments_id_tenant"),
        UniqueConstraint("tenant_id", "site_id", "code", name="uq_departments_tenant_site_code"),
        ForeignKeyConstraint(
            ["site_id", "tenant_id"],
            ["sites.id", "sites.tenant_id"],
            name="fk_departments_site_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_departments_tenant_site", "tenant_id", "site_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
