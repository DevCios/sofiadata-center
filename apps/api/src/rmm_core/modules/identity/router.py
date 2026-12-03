from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.config import get_settings
from rmm_core.modules.identity.dependencies import get_security_context
from rmm_core.modules.identity.schemas import (
    AuthUserOut,
    LoginRequest,
    MfaConfirmRequest,
    MfaConfirmResponse,
    MfaSetupResponse,
    MfaVerifyRequest,
    RefreshRequest,
    TokenResponse,
)
from rmm_core.modules.identity.service import (
    authenticate_user,
    build_auth_user_out,
    confirm_mfa_totp,
    revoke_all_user_sessions,
    revoke_current_session,
    rotate_refresh_session,
    setup_mfa_totp,
    verify_mfa_challenge,
)
from rmm_core.modules.users.models import User
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthenticationError
from rmm_core.shared.security import SecurityContext

router = APIRouter(prefix="/auth", tags=["Identity & Auth"])

REFRESH_COOKIE_NAME = "rmm_refresh_token"


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _set_refresh_cookie(response: Response, refresh_token: str | None) -> None:
    if not refresh_token:
        return
    settings = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
        path="/api/v1/auth",
    )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    result = authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/mfa/verify", response_model=TokenResponse)
def mfa_verify(
    payload: MfaVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    result = verify_mfa_challenge(
        db,
        challenge_token=payload.mfa_challenge_token,
        code=payload.code,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/mfa/setup", response_model=MfaSetupResponse)
def mfa_setup(
    ctx: SecurityContext = Depends(get_security_context),
    db: Session = Depends(get_db),
) -> MfaSetupResponse:
    return setup_mfa_totp(db, ctx=ctx)


@router.post("/mfa/confirm", response_model=MfaConfirmResponse)
def mfa_confirm(
    payload: MfaConfirmRequest,
    request: Request,
    ctx: SecurityContext = Depends(get_security_context),
    db: Session = Depends(get_db),
) -> MfaConfirmResponse:
    return confirm_mfa_totp(db, ctx=ctx, code=payload.code, ip_address=_client_ip(request))


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    cookie_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> TokenResponse:
    raw_token = (payload.refresh_token if payload else None) or cookie_token
    if not raw_token:
        raise AuthenticationError("Se requiere refresh token.", code="MISSING_REFRESH_TOKEN")
    result = rotate_refresh_session(
        db,
        raw_refresh_token=raw_token,
        ip_address=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    ctx: SecurityContext = Depends(get_security_context),
    db: Session = Depends(get_db),
) -> None:
    revoke_current_session(db, ctx=ctx, ip_address=_client_ip(request))
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/api/v1/auth")


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    request: Request,
    response: Response,
    ctx: SecurityContext = Depends(get_security_context),
    db: Session = Depends(get_db),
) -> None:
    revoke_all_user_sessions(
        db,
        target_user_id=ctx.user_id,
        actor_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        reason="logout_all",
        ip_address=_client_ip(request),
    )
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/api/v1/auth")


@router.get("/me", response_model=AuthUserOut)
def get_me(
    ctx: SecurityContext = Depends(get_security_context),
    db: Session = Depends(get_db),
) -> AuthUserOut:
    user = db.execute(select(User).where(User.id == ctx.user_id)).scalar_one()
    return build_auth_user_out(db, user)
