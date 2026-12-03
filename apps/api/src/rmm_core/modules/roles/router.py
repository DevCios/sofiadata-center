from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.roles.models import Permission, Role
from rmm_core.modules.roles.schemas import PermissionOut, RoleOut
from rmm_core.shared.db import get_db
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Roles & Permissions"])


@router.get("/roles", response_model=list[RoleOut])
def list_roles(
    _ctx: SecurityContext = Depends(require_permission("roles:read")),
    db: Session = Depends(get_db),
) -> list[RoleOut]:
    roles = list(db.execute(select(Role).order_by(Role.scope, Role.code)).scalars())
    return [RoleOut.model_validate(role) for role in roles]


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(
    _ctx: SecurityContext = Depends(require_permission("roles:read")),
    db: Session = Depends(get_db),
) -> list[PermissionOut]:
    perms = list(db.execute(select(Permission).order_by(Permission.domain, Permission.code)).scalars())
    return [PermissionOut.model_validate(perm) for perm in perms]
