from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.identity.service import revoke_all_user_sessions
from rmm_core.modules.roles.models import Role
from rmm_core.modules.tenants.models import Tenant
from rmm_core.modules.users.models import User, UserMembership
from rmm_core.modules.users.schemas import (
    RevokeSessionsOut,
    UserCreate,
    UserMembershipOut,
    UserOut,
    UserUpdate,
)
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, ConflictError, DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import ROLE_HIERARCHY, SecurityContext, hash_password

router = APIRouter(prefix="/users", tags=["Users"])


def _serialize_user(user: User, tenant_scope: uuid.UUID | None = None) -> UserOut:
    memberships = [
        UserMembershipOut(
            id=m.id,
            tenant_id=m.tenant_id,
            role_code=m.role.code,
            role_name=m.role.name,
            scope=m.role.scope,
            status=m.status,
            allowed_site_ids=m.allowed_site_ids,
        )
        for m in user.memberships
        if tenant_scope is None or m.tenant_id == tenant_scope
    ]
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_mfa_enabled=user.is_mfa_enabled,
        mfa_required=user.mfa_required,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        memberships=memberships,
    )


def _assert_can_assign_role(ctx: SecurityContext, target_role: Role, target_tenant_id: uuid.UUID | None) -> None:
    actor_rank = ROLE_HIERARCHY.get(ctx.role_code, 0)
    target_rank = ROLE_HIERARCHY.get(target_role.code, 999)
    if target_rank > actor_rank:
        raise AuthorizationError(
            "No puede asignar un rol con privilegios superiores al suyo.",
            code="PRIVILEGE_ESCALATION_DENIED",
        )
    if target_role.scope == "platform":
        if not ctx.is_platform_scope:
            raise AuthorizationError(
                "Solo roles de plataforma pueden asignar roles de alcance global.",
                code="PRIVILEGE_ESCALATION_DENIED",
            )
        if target_tenant_id is not None:
            raise DomainError(
                "Un rol de plataforma no debe asociarse a un tenant_id específico.",
                code="INVALID_ROLE_SCOPE",
            )
    else:
        if target_tenant_id is None:
            raise DomainError(
                "Un rol de tenant requiere un tenant_id válido.",
                code="TENANT_REQUIRED_FOR_ROLE",
            )
        if not ctx.is_platform_scope and target_tenant_id != ctx.tenant_id:
            raise AuthorizationError(
                "No puede asignar usuarios fuera de su propio tenant.",
                code="TENANT_ACCESS_DENIED",
            )


@router.get("", response_model=PaginatedResponse[UserOut])
def list_users(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("users:read")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[UserOut]:
    if ctx.is_platform_scope and ctx.tenant_id is None:
        stmt = select(User).where(User.deleted_at.is_(None))
        count_stmt = select(func.count()).select_from(User).where(User.deleted_at.is_(None))
        tenant_scope = None
    else:
        tenant_id = ctx.require_tenant_id()
        stmt = (
            select(User)
            .join(UserMembership, UserMembership.user_id == User.id)
            .where(
                User.deleted_at.is_(None),
                UserMembership.tenant_id == tenant_id,
                UserMembership.status == "active",
            )
            .distinct()
        )
        count_stmt = (
            select(func.count(func.distinct(User.id)))
            .select_from(User)
            .join(UserMembership, UserMembership.user_id == User.id)
            .where(
                User.deleted_at.is_(None),
                UserMembership.tenant_id == tenant_id,
                UserMembership.status == "active",
            )
        )
        tenant_scope = tenant_id

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(User.created_at.desc()).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([_serialize_user(u, tenant_scope) for u in rows], total, params)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("users:create")),
    db: Session = Depends(get_db),
) -> UserOut:
    role = db.execute(select(Role).where(Role.code == payload.role_code)).scalar_one_or_none()
    if role is None:
        raise DomainError("Rol especificado no existe.", code="ROLE_NOT_FOUND")

    target_tenant_id = payload.tenant_id if payload.tenant_id is not None else ctx.tenant_id
    if role.scope == "platform":
        target_tenant_id = None

    _assert_can_assign_role(ctx, role, target_tenant_id)

    if target_tenant_id is not None:
        tenant_exists = db.execute(
            select(Tenant.id).where(Tenant.id == target_tenant_id, Tenant.deleted_at.is_(None))
        ).scalar_one_or_none()
        if tenant_exists is None:
            raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")

    normalized_email = payload.email.strip().lower()
    dup = db.execute(select(User.id).where(User.email == normalized_email)).scalar_one_or_none()
    if dup is not None:
        raise ConflictError("Ya existe un usuario con ese correo electrónico.", code="USER_EMAIL_EXISTS")

    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        mfa_required=role.requires_mfa,
    )
    db.add(user)
    db.flush()

    membership = UserMembership(
        user_id=user.id,
        tenant_id=target_tenant_id,
        role_id=role.id,
        allowed_site_ids=[str(sid) for sid in payload.allowed_site_ids] if payload.allowed_site_ids else None,
        status="active",
    )
    db.add(membership)
    db.flush()

    record_audit(
        db,
        action="user.created",
        resource_type="user",
        resource_id=user.id,
        tenant_id=target_tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"email": user.email, "role_code": role.code},
    )
    db.flush()
    db.refresh(user)
    result = _serialize_user(user, None if ctx.is_platform_scope and ctx.tenant_id is None else target_tenant_id)
    db.commit()
    return result


def _is_shared_with_other_tenants(ctx: SecurityContext, user: User) -> bool:
    """True when a tenant-scoped actor targets a user who also belongs elsewhere."""
    if ctx.is_platform_scope:
        return False
    return any(m.tenant_id != ctx.tenant_id and m.status != "revoked" for m in user.memberships)


def _get_scoped_user(db: Session, ctx: SecurityContext, user_id: uuid.UUID) -> User:
    user = db.execute(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("Usuario no encontrado.", code="USER_NOT_FOUND")

    if (not ctx.is_platform_scope or ctx.tenant_id is not None) and not any(
        m.tenant_id == ctx.tenant_id and m.status != "revoked" for m in user.memberships
    ):
        raise NotFoundError("Usuario no encontrado.", code="USER_NOT_FOUND")
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("users:read")),
    db: Session = Depends(get_db),
) -> UserOut:
    user = _get_scoped_user(db, ctx, user_id)
    tenant_scope = None if ctx.is_platform_scope and ctx.tenant_id is None else ctx.tenant_id
    return _serialize_user(user, tenant_scope)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("users:update")),
    db: Session = Depends(get_db),
) -> UserOut:
    user = _get_scoped_user(db, ctx, user_id)
    shared = _is_shared_with_other_tenants(ctx, user)

    if payload.full_name is not None:
        if shared:
            raise AuthorizationError(
                "El usuario pertenece a otras empresas; solo la plataforma puede cambiar su identidad.",
                code="SHARED_USER_IDENTITY",
            )
        user.full_name = payload.full_name.strip()
    if payload.is_active is not None:
        if shared:
            # Only this tenant's access changes; other memberships stay untouched.
            for m in user.memberships:
                if m.tenant_id == ctx.tenant_id and m.status != "revoked":
                    m.status = "active" if payload.is_active else "suspended"
        else:
            user.is_active = payload.is_active

    if payload.role_code is not None:
        new_role = db.execute(select(Role).where(Role.code == payload.role_code)).scalar_one_or_none()
        if new_role is None:
            raise DomainError("Rol especificado no existe.", code="ROLE_NOT_FOUND")
        target_membership = next(
            (m for m in user.memberships if (ctx.tenant_id is None or m.tenant_id == ctx.tenant_id)),
            None,
        )
        if target_membership is None:
            raise NotFoundError("Membresía no encontrada.", code="MEMBERSHIP_NOT_FOUND")
        _assert_can_assign_role(ctx, new_role, target_membership.tenant_id)
        target_membership.role_id = new_role.id
        if new_role.requires_mfa:
            user.mfa_required = True

    if payload.allowed_site_ids is not None:
        for m in user.memberships:
            if ctx.tenant_id is None or m.tenant_id == ctx.tenant_id:
                m.allowed_site_ids = [str(sid) for sid in payload.allowed_site_ids]

    record_audit(
        db,
        action="user.updated",
        resource_type="user",
        resource_id=user.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"updated_fields": sorted(payload.model_dump(exclude_unset=True).keys())},
    )
    db.flush()
    db.refresh(user)
    tenant_scope = None if ctx.is_platform_scope and ctx.tenant_id is None else ctx.tenant_id
    result = _serialize_user(user, tenant_scope)
    db.commit()
    return result


@router.post("/{user_id}/revoke-sessions", response_model=RevokeSessionsOut)
def revoke_user_sessions(
    user_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("users:update")),
    db: Session = Depends(get_db),
) -> RevokeSessionsOut:
    user = _get_scoped_user(db, ctx, user_id)
    if _is_shared_with_other_tenants(ctx, user):
        raise AuthorizationError(
            "El usuario pertenece a otras empresas; solo la plataforma puede revocar sus sesiones.",
            code="SHARED_USER_SESSIONS",
        )
    count = revoke_all_user_sessions(
        db,
        target_user_id=user.id,
        actor_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        reason="admin_revoked",
        ip_address=client_ip(request),
    )
    return RevokeSessionsOut(user_id=user.id, revoked_sessions=count)
