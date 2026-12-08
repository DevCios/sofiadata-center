from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.config import get_settings
from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.identity.models import UserSession
from rmm_core.modules.tenants.models import Tenant
from rmm_core.modules.users.models import User, UserMembership
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import (
    AuthenticationError,
    AuthorizationError,
    DomainError,
    NotFoundError,
    RateLimitError,
)
from rmm_core.shared.http import client_ip
from rmm_core.shared.rate_limit import get_state_store
from rmm_core.shared.rls import apply_rls_context
from rmm_core.shared.security import PLATFORM_ROLES, SecurityContext, decode_token

_bearer = HTTPBearer(auto_error=False)

# Only routes reachable by a user who still has to enrol mandatory MFA (ADR-0007).
_MFA_ENROLLMENT_PATHS = frozenset(
    f"/api/v1/auth/{name}" for name in ("mfa/setup", "mfa/confirm", "me", "logout", "logout-all")
)


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def get_security_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: Session = Depends(get_db),
) -> SecurityContext:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Se requiere autenticación Bearer.", code="MISSING_TOKEN")

    payload = decode_token(credentials.credentials, expected_type="access")
    try:
        user_id = uuid.UUID(str(payload["sub"]))
        session_id = uuid.UUID(str(payload["sid"]))
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Token malformado.", code="INVALID_TOKEN") from exc

    store = get_state_store()
    if store.is_session_revoked(session_id):
        raise AuthenticationError("Sesión revocada.", code="SESSION_REVOKED")

    # Per verified user, not per IP (ADR-0013): people and agents behind the same
    # NAT do not share a quota, and forged tokens never reach this point.
    if not store.check_rate_limit(
        f"user_api:{user_id}", limit=get_settings().api_user_rate_limit_per_minute, window_seconds=60
    ):
        raise RateLimitError("Demasiadas peticiones de este usuario. Espere un minuto.")

    session = db.execute(select(UserSession).where(UserSession.id == session_id)).scalar_one_or_none()
    if session is None or session.revoked_at is not None:
        raise AuthenticationError("Sesión inválida o revocada.", code="SESSION_REVOKED")
    if _ensure_utc(session.expires_at) <= datetime.now(timezone.utc):
        raise AuthenticationError("Sesión expirada.", code="SESSION_EXPIRED")

    user = db.execute(
        select(User).where(User.id == user_id, User.is_active.is_(True), User.deleted_at.is_(None))
    ).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("Usuario inactivo o inexistente.", code="USER_INACTIVE")

    active_memberships = [m for m in user.memberships if m.status == "active"]
    if not active_memberships:
        raise AuthorizationError("El usuario no posee membresías activas.", code="NO_ACTIVE_MEMBERSHIP")

    requested_tenant_id: uuid.UUID | None = None
    if x_tenant_id:
        try:
            requested_tenant_id = uuid.UUID(x_tenant_id)
        except ValueError as exc:
            raise DomainError("Header X-Tenant-ID inválido.", code="INVALID_TENANT_HEADER") from exc

    selected: UserMembership | None = None
    is_platform_scope = False
    effective_tenant_id: uuid.UUID | None = None

    platform_memberships = [
        m for m in active_memberships if m.tenant_id is None and m.role.code in PLATFORM_ROLES
    ]

    if platform_memberships:
        selected = platform_memberships[0]
        is_platform_scope = True
        if requested_tenant_id is not None:
            apply_rls_context(db, tenant_id=None, is_platform_scope=True)
            tenant_exists = db.execute(
                select(Tenant.id).where(Tenant.id == requested_tenant_id, Tenant.deleted_at.is_(None))
            ).scalar_one_or_none()
            if tenant_exists is None:
                raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")
            effective_tenant_id = requested_tenant_id
    else:
        if requested_tenant_id is not None:
            for m in active_memberships:
                if m.tenant_id == requested_tenant_id:
                    selected = m
                    effective_tenant_id = m.tenant_id
                    break
            if selected is None:
                record_audit(
                    db,
                    action="auth.tenant_access_denied",
                    resource_type="tenant",
                    resource_id=requested_tenant_id,
                    outcome="denied",
                    actor_id=user.id,
                    ip_address=client_ip(request),
                    metadata={"requested_tenant_id": str(requested_tenant_id)},
                )
                db.commit()
                raise AuthorizationError(
                    "No tiene permisos para operar sobre el tenant solicitado.",
                    code="TENANT_ACCESS_DENIED",
                )
        elif len(active_memberships) == 1:
            selected = active_memberships[0]
            effective_tenant_id = selected.tenant_id
        else:
            raise DomainError(
                "Debe especificar el header X-Tenant-ID al pertenecer a múltiples empresas.",
                code="TENANT_CONTEXT_REQUIRED",
            )

    if (
        (user.mfa_required or selected.role.requires_mfa)
        and not user.is_mfa_enabled
        and request.url.path not in _MFA_ENROLLMENT_PATHS
    ):
        raise AuthorizationError(
            "Debe configurar MFA antes de continuar.",
            code="MFA_SETUP_REQUIRED",
        )

    perms = frozenset(p.code for p in selected.role.permissions)
    allowed_sites = (
        tuple(uuid.UUID(s) for s in selected.allowed_site_ids)
        if selected.allowed_site_ids
        else None
    )

    # Enforce PostgreSQL Row-Level Security transaction-locally
    apply_rls_context(db, tenant_id=effective_tenant_id, is_platform_scope=is_platform_scope)

    return SecurityContext(
        user_id=user.id,
        email=user.email,
        session_id=session.id,
        tenant_id=effective_tenant_id,
        role_code=selected.role.code,
        is_platform_scope=is_platform_scope,
        permissions=perms,
        allowed_site_ids=allowed_sites,
    )


def require_permission(
    permission_code: str,
    *,
    require_tenant: bool = False,
) -> Callable[..., SecurityContext]:
    def _checker(
        request: Request,
        ctx: SecurityContext = Depends(get_security_context),
        db: Session = Depends(get_db),
    ) -> SecurityContext:
        if not ctx.has_permission(permission_code):
            record_audit(
                db,
                action="auth.permission_denied",
                resource_type="permission",
                outcome="denied",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.user_id,
                ip_address=client_ip(request),
                metadata={"required_permission": permission_code, "role": ctx.role_code},
            )
            db.commit()
            raise AuthorizationError(
                f"Permiso requerido insuficiente: {permission_code}.",
                code="INSUFFICIENT_PERMISSIONS",
            )
        if require_tenant and ctx.tenant_id is None:
            raise DomainError(
                "Esta operación requiere seleccionar un tenant mediante X-Tenant-ID.",
                code="TENANT_CONTEXT_REQUIRED",
            )
        return ctx

    return _checker
