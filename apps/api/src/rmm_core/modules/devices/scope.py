"""Site-level visibility for users restricted with allowed_site_ids."""

from __future__ import annotations

import uuid
from typing import Any, TypeVar

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from rmm_core.modules.devices.models import Device
from rmm_core.shared.errors import AuthorizationError, NotFoundError
from rmm_core.shared.security import SecurityContext

StmtT = TypeVar("StmtT", bound=Select[Any])


def visible_device_ids(ctx: SecurityContext) -> Select[Any] | None:
    """Subquery of device ids the user may see, or None when not site-restricted."""
    if ctx.allowed_site_ids is None:
        return None
    return select(Device.id).where(
        Device.tenant_id == ctx.require_tenant_id(),
        Device.site_id.in_(ctx.allowed_site_ids),
    )


def apply_device_scope(stmt: StmtT, ctx: SecurityContext, device_id_column: Any) -> StmtT:
    scope = visible_device_ids(ctx)
    return stmt if scope is None else stmt.where(device_id_column.in_(scope))


def get_scoped_device(db: Session, ctx: SecurityContext, device_id: uuid.UUID) -> Device:
    stmt = select(Device).where(Device.id == device_id, Device.tenant_id == ctx.require_tenant_id())
    device = db.execute(apply_device_scope(stmt, ctx, Device.id)).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")
    return device


def ensure_site_allowed(ctx: SecurityContext, site_id: uuid.UUID | None) -> None:
    if ctx.allowed_site_ids is not None and site_id not in ctx.allowed_site_ids:
        raise AuthorizationError("No tiene acceso a esa sucursal.", code="SITE_ACCESS_DENIED")
