from __future__ import annotations

import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.config import get_settings
from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.identity.models import UserMfaMethod, UserSession
from rmm_core.modules.identity.schemas import (
    AuthUserOut,
    MembershipSummaryOut,
    MfaConfirmResponse,
    MfaSetupResponse,
    TokenResponse,
)
from rmm_core.modules.tenants.models import Tenant
from rmm_core.modules.users.models import User
from rmm_core.shared.db import utcnow
from rmm_core.shared.errors import AuthenticationError, DomainError, RateLimitError
from rmm_core.shared.rate_limit import get_state_store
from rmm_core.shared.rls import apply_rls_context
from rmm_core.shared.security import (
    SecurityContext,
    build_totp_uri,
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    decrypt_mfa_secret,
    encrypt_mfa_secret,
    generate_opaque_token,
    generate_totp_secret,
    hash_token,
    match_totp_step,
    verify_password,
)


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def build_auth_user_out(db: Session, user: User) -> AuthUserOut:
    apply_rls_context(db, tenant_id=None, is_platform_scope=True)
    tenant_ids = [m.tenant_id for m in user.memberships if m.tenant_id is not None and m.status == "active"]
    tenant_names: dict[uuid.UUID, str] = {}
    if tenant_ids:
        rows = db.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(tenant_ids))).all()
        tenant_names = {tid: name for tid, name in rows}

    memberships = [
        MembershipSummaryOut(
            tenant_id=m.tenant_id,
            tenant_name=tenant_names.get(m.tenant_id) if m.tenant_id else None,
            role_code=m.role.code,
            role_name=m.role.name,
            scope=m.role.scope,
            permissions=sorted(p.code for p in m.role.permissions),
        )
        for m in user.memberships
        if m.status == "active"
    ]
    return AuthUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_mfa_enabled=user.is_mfa_enabled,
        mfa_required=user.mfa_required,
        memberships=memberships,
    )


def _issue_session(
    db: Session,
    *,
    user: User,
    ip_address: str | None,
    user_agent: str | None,
    token_family_id: uuid.UUID | None = None,
) -> TokenResponse:
    settings = get_settings()
    raw_refresh = generate_opaque_token()
    session = UserSession(
        user_id=user.id,
        refresh_token_hash=hash_token(raw_refresh),
        token_family_id=token_family_id or uuid.uuid4(),
        ip_address=ip_address,
        user_agent=user_agent,
        expires_at=utcnow() + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(session)
    user.last_login_at = utcnow()
    user.failed_login_attempts = 0
    user.locked_until = None
    db.flush()

    access_token = create_access_token(
        user_id=user.id,
        session_id=session.id,
        email=user.email,
        settings=settings,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
        mfa_setup_required=bool(user.mfa_required and not user.is_mfa_enabled),
        user=build_auth_user_out(db, user),
    )


def authenticate_user(
    db: Session,
    *,
    email: str,
    password: str,
    ip_address: str | None,
    user_agent: str | None,
) -> TokenResponse:
    settings = get_settings()
    normalized_email = email.strip().lower()

    store = get_state_store()
    if not store.check_rate_limit(f"login:{ip_address or 'unknown'}:{normalized_email}", limit=10, window_seconds=60):
        raise RateLimitError("Demasiados intentos de inicio de sesión. Intente más tarde.")

    user = db.execute(
        select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        record_audit(
            db,
            action="auth.login_failed",
            resource_type="user",
            outcome="failure",
            ip_address=ip_address,
            metadata={"email": normalized_email, "reason": "invalid_credentials"},
        )
        db.commit()
        raise AuthenticationError("Credenciales inválidas.", code="INVALID_CREDENTIALS")

    if user.locked_until and _ensure_utc(user.locked_until) > utcnow():
        record_audit(
            db,
            action="auth.login_locked",
            resource_type="user",
            resource_id=user.id,
            actor_id=user.id,
            outcome="denied",
            ip_address=ip_address,
        )
        db.commit()
        raise AuthenticationError(
            "Cuenta temporalmente bloqueada por múltiples intentos fallidos.",
            code="ACCOUNT_LOCKED",
        )

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.max_failed_login_attempts:
            user.locked_until = utcnow() + timedelta(minutes=settings.account_lockout_minutes)
        record_audit(
            db,
            action="auth.login_failed",
            resource_type="user",
            resource_id=user.id,
            actor_id=user.id,
            outcome="failure",
            ip_address=ip_address,
            metadata={"failed_attempts": user.failed_login_attempts},
        )
        db.commit()
        raise AuthenticationError("Credenciales inválidas.", code="INVALID_CREDENTIALS")

    if user.is_mfa_enabled:
        challenge = create_mfa_challenge_token(user_id=user.id, settings=settings)
        record_audit(
            db,
            action="auth.mfa_challenge_issued",
            resource_type="user",
            resource_id=user.id,
            actor_id=user.id,
            outcome="success",
            ip_address=ip_address,
        )
        db.commit()
        return TokenResponse(
            mfa_required_challenge=True,
            mfa_challenge_token=challenge,
        )

    resp = _issue_session(db, user=user, ip_address=ip_address, user_agent=user_agent)
    record_audit(
        db,
        action="auth.login_success",
        resource_type="user",
        resource_id=user.id,
        actor_id=user.id,
        outcome="success",
        ip_address=ip_address,
    )
    db.commit()
    return resp


# Failed-guess budget per user for the MFA challenge (TOTP and recovery codes).
_MFA_VERIFY_LIMIT = 5
# All attempts, successful ones included (a hard cap for parallel guessing).
_MFA_VERIFY_ATTEMPTS_LIMIT = 30
_MFA_VERIFY_WINDOW_SECONDS = 300
_TOTP_CODE = re.compile(r"^\d{6}$")
_RECOVERY_CODE = re.compile(r"^([0-9A-F]{6})-?([0-9A-F]{6})$")


def _normalize_recovery_code(code: str) -> str | None:
    cleaned = code.strip().replace(" ", "").upper()
    match = _RECOVERY_CODE.match(cleaned)
    return f"{match.group(1)}-{match.group(2)}" if match else None


def _consume_recovery_code(db: Session, user_id: uuid.UUID, code: str) -> int | None:
    """Burn a recovery code. Returns the codes left, or None if it is not valid."""
    normalized = _normalize_recovery_code(code)
    if normalized is None:
        return None
    method = db.execute(
        select(UserMfaMethod)
        .where(
            UserMfaMethod.user_id == user_id,
            UserMfaMethod.method_type == "recovery_codes",
            UserMfaMethod.is_verified.is_(True),
            UserMfaMethod.revoked_at.is_(None),
        )
        .order_by(UserMfaMethod.created_at.desc())
        .limit(1)
        .with_for_update()
    ).scalar_one_or_none()
    if method is None:
        return None
    hashes = [h for h in decrypt_mfa_secret(method.secret_encrypted).split("\n") if h]
    candidate = hash_token(normalized)
    matched = next((h for h in hashes if hmac.compare_digest(h, candidate)), None)
    if matched is None:
        return None
    remaining = [h for h in hashes if h != matched]
    method.secret_encrypted = encrypt_mfa_secret("\n".join(remaining))
    method.last_used_at = utcnow()
    return len(remaining)


# A step is valid for at most (2 * window + 1) * 30 s; keep it a bit longer.
_TOTP_REUSE_TTL_SECONDS = 150


def _consume_totp_code(user_id: uuid.UUID, secret: str, code: str) -> bool:
    """Accept a TOTP code only once: its time step is burned in Redis after use."""
    step = match_totp_step(secret, code)
    if step is None:
        return False
    return get_state_store().register_nonce(
        "totp", f"{user_id}:{step}", ttl_seconds=_TOTP_REUSE_TTL_SECONDS
    )


def verify_mfa_challenge(
    db: Session,
    *,
    challenge_token: str,
    code: str,
    ip_address: str | None,
    user_agent: str | None,
) -> TokenResponse:
    payload = decode_token(challenge_token, expected_type="mfa_challenge")
    user_id = uuid.UUID(str(payload["sub"]))

    user = db.execute(
        select(User).where(User.id == user_id, User.is_active.is_(True), User.deleted_at.is_(None))
    ).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("Usuario inválido.", code="INVALID_CREDENTIALS")

    # Only wrong codes spend the guess budget, so a user who signs in often is not
    # locked out. The atomic cap on all attempts bounds guesses sent in parallel
    # before their failures are counted.
    store = get_state_store()
    failures_key = f"mfa_verify_fail:{user.id}"
    if store.failures_exceeded(failures_key, limit=_MFA_VERIFY_LIMIT) or not store.check_rate_limit(
        f"mfa_verify:{user.id}", limit=_MFA_VERIFY_ATTEMPTS_LIMIT, window_seconds=_MFA_VERIFY_WINDOW_SECONDS
    ):
        raise RateLimitError("Demasiados intentos de verificación MFA. Espere unos minutos.")

    method = db.execute(
        select(UserMfaMethod).where(
            UserMfaMethod.user_id == user.id,
            UserMfaMethod.method_type == "totp",
            UserMfaMethod.is_verified.is_(True),
            UserMfaMethod.revoked_at.is_(None),
        )
    ).scalar_one_or_none()
    if method is None:
        raise AuthenticationError("Método MFA no disponible.", code="MFA_NOT_CONFIGURED")

    recovery_remaining: int | None = None
    if _TOTP_CODE.match(code.strip().replace(" ", "")):
        verified = _consume_totp_code(user.id, decrypt_mfa_secret(method.secret_encrypted), code)
    else:
        recovery_remaining = _consume_recovery_code(db, user.id, code)
        verified = recovery_remaining is not None
    if not verified:
        store.record_failure(failures_key, window_seconds=_MFA_VERIFY_WINDOW_SECONDS)
        record_audit(
            db,
            action="auth.mfa_failed",
            resource_type="user",
            resource_id=user.id,
            actor_id=user.id,
            outcome="failure",
            ip_address=ip_address,
        )
        db.commit()
        raise AuthenticationError("Código MFA inválido.", code="INVALID_MFA_CODE")

    if recovery_remaining is None:
        method.last_used_at = utcnow()
    resp = _issue_session(db, user=user, ip_address=ip_address, user_agent=user_agent)
    record_audit(
        db,
        action="auth.mfa_recovery_code_used" if recovery_remaining is not None else "auth.mfa_verified",
        resource_type="user",
        resource_id=user.id,
        actor_id=user.id,
        outcome="success",
        ip_address=ip_address,
        metadata={"recovery_codes_remaining": recovery_remaining} if recovery_remaining is not None else None,
    )
    db.commit()
    if recovery_remaining is not None:
        resp = resp.model_copy(
            update={"mfa_recovery_used": True, "recovery_codes_remaining": recovery_remaining}
        )
    return resp


def setup_mfa_totp(db: Session, *, ctx: SecurityContext) -> MfaSetupResponse:
    settings = get_settings()
    branding = settings.load_branding()
    issuer = str(branding.get("product_name", "Enterprise RMM"))

    # Revoke any prior unverified pending setup
    pending = db.execute(
        select(UserMfaMethod).where(
            UserMfaMethod.user_id == ctx.user_id,
            UserMfaMethod.method_type == "totp",
            UserMfaMethod.is_verified.is_(False),
            UserMfaMethod.revoked_at.is_(None),
        )
    ).scalars().all()
    for item in pending:
        item.revoked_at = utcnow()

    secret = generate_totp_secret()
    method = UserMfaMethod(
        user_id=ctx.user_id,
        method_type="totp",
        secret_encrypted=encrypt_mfa_secret(secret, settings),
        is_verified=False,
    )
    db.add(method)
    db.commit()

    return MfaSetupResponse(
        secret=secret,
        provisioning_uri=build_totp_uri(secret, ctx.email, issuer),
    )


def confirm_mfa_totp(
    db: Session,
    *,
    ctx: SecurityContext,
    code: str,
    ip_address: str | None,
) -> MfaConfirmResponse:
    method = db.execute(
        select(UserMfaMethod)
        .where(
            UserMfaMethod.user_id == ctx.user_id,
            UserMfaMethod.method_type == "totp",
            UserMfaMethod.is_verified.is_(False),
            UserMfaMethod.revoked_at.is_(None),
        )
        .order_by(UserMfaMethod.created_at.desc())
    ).scalar_one_or_none()
    if method is None:
        raise DomainError("No existe una configuración MFA pendiente.", code="MFA_SETUP_NOT_FOUND")

    secret = decrypt_mfa_secret(method.secret_encrypted)
    if not _consume_totp_code(ctx.user_id, secret, code):
        raise AuthenticationError("Código TOTP inválido.", code="INVALID_MFA_CODE")

    # Revoke older verified TOTP methods if rotating
    older = db.execute(
        select(UserMfaMethod).where(
            UserMfaMethod.user_id == ctx.user_id,
            UserMfaMethod.method_type == "totp",
            UserMfaMethod.is_verified.is_(True),
            UserMfaMethod.revoked_at.is_(None),
        )
    ).scalars().all()
    for old in older:
        old.revoked_at = utcnow()

    # New recovery codes replace any earlier set.
    old_recovery = db.execute(
        select(UserMfaMethod).where(
            UserMfaMethod.user_id == ctx.user_id,
            UserMfaMethod.method_type == "recovery_codes",
            UserMfaMethod.revoked_at.is_(None),
        )
    ).scalars().all()
    for old_set in old_recovery:
        old_set.revoked_at = utcnow()

    method.is_verified = True
    method.last_used_at = utcnow()

    user = db.execute(select(User).where(User.id == ctx.user_id)).scalar_one()
    user.is_mfa_enabled = True

    recovery_codes = [f"{secrets.token_hex(3).upper()}-{secrets.token_hex(3).upper()}" for _ in range(8)]
    hashed_bundle = "\n".join(hash_token(c) for c in recovery_codes)
    db.add(
        UserMfaMethod(
            user_id=ctx.user_id,
            method_type="recovery_codes",
            secret_encrypted=encrypt_mfa_secret(hashed_bundle),
            is_verified=True,
        )
    )
    record_audit(
        db,
        action="auth.mfa_enabled",
        resource_type="user",
        resource_id=ctx.user_id,
        actor_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        outcome="success",
        ip_address=ip_address,
    )
    db.commit()
    return MfaConfirmResponse(is_mfa_enabled=True, recovery_codes=recovery_codes)


def rotate_refresh_session(
    db: Session,
    *,
    raw_refresh_token: str,
    ip_address: str | None,
    user_agent: str | None,
) -> TokenResponse:
    settings = get_settings()
    token_hash = hash_token(raw_refresh_token)
    session = db.execute(
        select(UserSession).where(UserSession.refresh_token_hash == token_hash)
    ).scalar_one_or_none()
    if session is None:
        raise AuthenticationError("Refresh token inválido.", code="INVALID_REFRESH_TOKEN")

    store = get_state_store()
    ttl = settings.jwt_access_token_expire_minutes * 60

    # Refresh token reuse detection -> revoke entire family!
    if session.revoked_at is not None:
        family_sessions = db.execute(
            select(UserSession).where(UserSession.token_family_id == session.token_family_id)
        ).scalars().all()
        now = utcnow()
        for fam in family_sessions:
            if fam.revoked_at is None:
                fam.revoked_at = now
                fam.revoke_reason = "refresh_reuse_detected"
            store.revoke_session_id(fam.id, ttl)
        record_audit(
            db,
            action="auth.refresh_reuse_detected",
            resource_type="session",
            resource_id=session.id,
            actor_id=session.user_id,
            outcome="denied",
            ip_address=ip_address,
            metadata={"token_family_id": str(session.token_family_id)},
        )
        db.commit()
        raise AuthenticationError(
            "Reutilización de token detectada. Todas las sesiones relacionadas fueron revocadas.",
            code="REFRESH_TOKEN_REUSE",
        )

    if _ensure_utc(session.expires_at) <= utcnow():
        session.revoked_at = utcnow()
        session.revoke_reason = "expired"
        db.commit()
        raise AuthenticationError("Refresh token expirado.", code="SESSION_EXPIRED")

    user = db.execute(
        select(User).where(
            User.id == session.user_id,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("Usuario inactivo.", code="USER_INACTIVE")

    session.revoked_at = utcnow()
    session.revoke_reason = "rotated"
    store.revoke_session_id(session.id, ttl)

    resp = _issue_session(
        db,
        user=user,
        ip_address=ip_address,
        user_agent=user_agent,
        token_family_id=session.token_family_id,
    )
    record_audit(
        db,
        action="auth.session_refreshed",
        resource_type="session",
        resource_id=session.id,
        actor_id=user.id,
        outcome="success",
        ip_address=ip_address,
    )
    db.commit()
    return resp


def revoke_current_session(db: Session, *, ctx: SecurityContext, ip_address: str | None) -> None:
    settings = get_settings()
    session = db.execute(
        select(UserSession).where(UserSession.id == ctx.session_id)
    ).scalar_one_or_none()
    if session and session.revoked_at is None:
        session.revoked_at = utcnow()
        session.revoke_reason = "logout"
    get_state_store().revoke_session_id(ctx.session_id, settings.jwt_access_token_expire_minutes * 60)
    record_audit(
        db,
        action="auth.logout",
        resource_type="session",
        resource_id=ctx.session_id,
        actor_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        outcome="success",
        ip_address=ip_address,
    )
    db.commit()


def revoke_all_user_sessions(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID | None,
    reason: str,
    ip_address: str | None,
) -> int:
    settings = get_settings()
    ttl = settings.jwt_access_token_expire_minutes * 60
    store = get_state_store()
    sessions = db.execute(
        select(UserSession).where(
            UserSession.user_id == target_user_id,
            UserSession.revoked_at.is_(None),
        )
    ).scalars().all()
    now = utcnow()
    for sess in sessions:
        sess.revoked_at = now
        sess.revoke_reason = reason
        store.revoke_session_id(sess.id, ttl)

    record_audit(
        db,
        action="auth.sessions_revoked_all",
        resource_type="user",
        resource_id=target_user_id,
        actor_id=actor_id,
        tenant_id=tenant_id,
        outcome="success",
        ip_address=ip_address,
        metadata={"revoked_count": len(sessions), "reason": reason},
    )
    db.commit()
    return len(sessions)
