from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.devices.models import Device
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.integrations.meshcentral_adapter import MeshCentralAdapter
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.modules.remote_access.models import RemoteAccessPolicy, RemoteSession
from rmm_core.modules.remote_access.schemas import (
    RemoteAccessPolicyOut,
    RemoteAccessPolicyUpdate,
    RemoteConsentPromptOut,
    RemoteSessionConsentRequest,
    RemoteSessionCreate,
    RemoteSessionOut,
)
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, DomainError, NotFoundError
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(prefix="/remote-access", tags=["Remote Access (MeshCentral)"])
agent_router = APIRouter(prefix="/agent/remote-sessions", tags=["Remote Access (Agent)"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _get_or_create_policy(db: Session, tenant_id: uuid.UUID) -> RemoteAccessPolicy:
    policy = db.execute(
        select(RemoteAccessPolicy).where(RemoteAccessPolicy.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if policy is None:
        policy = RemoteAccessPolicy(
            tenant_id=tenant_id,
            require_user_consent=True,
            allow_unattended_access=False,
            allowed_modes=["desktop", "terminal", "files"],
            max_session_minutes=60,
        )
        db.add(policy)
        db.flush()
    return policy


@router.get("/policy", response_model=RemoteAccessPolicyOut)
def get_remote_policy(
    ctx: SecurityContext = Depends(require_permission("remote:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteAccessPolicyOut:
    tenant_id = ctx.require_tenant_id()
    policy = _get_or_create_policy(db, tenant_id)
    db.refresh(policy)
    result = RemoteAccessPolicyOut.model_validate(policy)
    db.commit()
    return result


@router.patch("/policy", response_model=RemoteAccessPolicyOut)
def update_remote_policy(
    payload: RemoteAccessPolicyUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("remote:policy_write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteAccessPolicyOut:
    tenant_id = ctx.require_tenant_id()
    policy = _get_or_create_policy(db, tenant_id)

    updates = payload.model_dump(exclude_unset=True)
    if "allowed_modes" in updates and updates["allowed_modes"] is not None:
        valid = {"desktop", "terminal", "files"}
        modes = [m for m in updates["allowed_modes"] if m in valid]
        if not modes:
            raise DomainError("Debe permitir al menos un modo (desktop, terminal, files).", code="INVALID_MODES")
        updates["allowed_modes"] = modes

    for field_name, value in updates.items():
        setattr(policy, field_name, value)

    record_audit(
        db,
        action="remote.policy_updated",
        resource_type="remote_access_policy",
        resource_id=policy.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.flush()
    db.refresh(policy)
    result = RemoteAccessPolicyOut.model_validate(policy)
    db.commit()
    return result


@router.get("/sessions", response_model=PaginatedResponse[RemoteSessionOut])
def list_remote_sessions(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status"),
    device_id: uuid.UUID | None = Query(default=None),
    ctx: SecurityContext = Depends(require_permission("remote:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[RemoteSessionOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(RemoteSession).where(RemoteSession.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(RemoteSession).where(RemoteSession.tenant_id == tenant_id)

    if status_filter:
        stmt = stmt.where(RemoteSession.status == status_filter)
        count_stmt = count_stmt.where(RemoteSession.status == status_filter)
    if device_id:
        stmt = stmt.where(RemoteSession.device_id == device_id)
        count_stmt = count_stmt.where(RemoteSession.device_id == device_id)

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(desc(RemoteSession.created_at)).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([RemoteSessionOut.model_validate(r) for r in rows], total, params)


@router.post("/sessions", response_model=RemoteSessionOut, status_code=status.HTTP_201_CREATED)
def create_remote_session(
    payload: RemoteSessionCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("remote:connect", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteSessionOut:
    tenant_id = ctx.require_tenant_id()
    device = db.execute(
        select(Device).where(Device.id == payload.device_id, Device.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")
    if device.revoked_at is not None or device.status == "revoked":
        raise AuthorizationError("No se puede iniciar acceso remoto en un dispositivo revocado.", code="DEVICE_REVOKED")

    policy = _get_or_create_policy(db, tenant_id)
    if payload.mode not in (policy.allowed_modes or []):
        raise AuthorizationError(
            f"El modo '{payload.mode}' está deshabilitado por la política de acceso remoto del tenant.",
            code="REMOTE_MODE_FORBIDDEN",
        )

    if payload.access_type == "unattended" and not policy.allow_unattended_access:
        record_audit(
            db,
            action="remote.session_denied_policy",
            resource_type="device",
            resource_id=device.id,
            tenant_id=tenant_id,
            actor_id=ctx.user_id,
            outcome="denied",
            ip_address=_client_ip(request),
            metadata={"mode": payload.mode, "access_type": payload.access_type, "reason": payload.reason},
        )
        db.commit()
        raise AuthorizationError(
            "El acceso desatendido no está autorizado por la política de este tenant.",
            code="UNATTENDED_NOT_ALLOWED",
        )

    now = datetime.now(timezone.utc)
    ttl_seconds = policy.max_session_minutes * 60
    consent_required = payload.access_type == "attended" and policy.require_user_consent
    initial_status = "awaiting_consent" if consent_required else "active"

    session = RemoteSession(
        tenant_id=tenant_id,
        device_id=device.id,
        technician_user_id=ctx.user_id,
        provider="meshcentral",
        mode=payload.mode,
        access_type=payload.access_type,
        status=initial_status,
        reason=payload.reason.strip(),
        consent_required=consent_required,
        started_at=None if consent_required else now,
        expires_at=now + timedelta(seconds=ttl_seconds),
    )
    db.add(session)
    db.flush()

    adapter = MeshCentralAdapter()
    launch = adapter.create_session_launch(
        session_id=str(session.id),
        tenant_id=str(tenant_id),
        device_id=str(device.id),
        technician_id=str(ctx.user_id),
        mode=payload.mode,
        ttl_seconds=ttl_seconds,
    )
    session.external_session_ref = launch.external_session_ref
    session.provider_configured = launch.provider_configured
    if initial_status == "active":
        session.launch_url = launch.launch_url

    record_audit(
        db,
        action="remote.session_requested",
        resource_type="remote_session",
        resource_id=session.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={
            "device_id": str(device.id),
            "hostname": device.hostname,
            "mode": payload.mode,
            "access_type": payload.access_type,
            "status": initial_status,
            "reason": session.reason,
        },
    )
    db.flush()
    db.refresh(session)
    result = RemoteSessionOut.model_validate(session)
    db.commit()
    return result


@router.post("/sessions/{session_id}/consent", response_model=RemoteSessionOut)
def respond_session_consent(
    session_id: uuid.UUID,
    payload: RemoteSessionConsentRequest,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("remote:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteSessionOut:
    tenant_id = ctx.require_tenant_id()
    session = db.execute(
        select(RemoteSession).where(
            RemoteSession.id == session_id,
            RemoteSession.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("Sesión remota no encontrada.", code="REMOTE_SESSION_NOT_FOUND")
    if session.status != "awaiting_consent":
        raise DomainError("La sesión no está esperando consentimiento.", code="INVALID_SESSION_STATE")

    # The console can only withdraw a request. Granting consent belongs to the
    # person at the endpoint and arrives signed by its agent (ADR-0007).
    if payload.approved:
        record_audit(
            db,
            action="remote.consent_forbidden_from_console",
            resource_type="remote_session",
            resource_id=session.id,
            tenant_id=tenant_id,
            actor_id=ctx.user_id,
            outcome="denied",
            ip_address=_client_ip(request),
        )
        db.commit()
        raise AuthorizationError(
            "Solo el usuario del equipo remoto puede otorgar el consentimiento.",
            code="CONSENT_REQUIRES_ENDPOINT_USER",
        )

    session.status = "denied"
    session.ended_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="remote.consent_responded",
        resource_type="remote_session",
        resource_id=session.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        outcome="denied",
        ip_address=_client_ip(request),
        metadata={"approved": False},
    )
    db.flush()
    db.refresh(session)
    result = RemoteSessionOut.model_validate(session)
    db.commit()
    return result


@router.post("/sessions/{session_id}/end", response_model=RemoteSessionOut)
def end_remote_session(
    session_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("remote:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteSessionOut:
    tenant_id = ctx.require_tenant_id()
    session = db.execute(
        select(RemoteSession).where(
            RemoteSession.id == session_id,
            RemoteSession.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("Sesión remota no encontrada.", code="REMOTE_SESSION_NOT_FOUND")

    session.status = "ended"
    session.ended_at = datetime.now(timezone.utc)
    session.launch_url = None

    record_audit(
        db,
        action="remote.session_ended",
        resource_type="remote_session",
        resource_id=session.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.flush()
    db.refresh(session)
    result = RemoteSessionOut.model_validate(session)
    db.commit()
    return result


@router.post("/sessions/{session_id}/revoke", response_model=RemoteSessionOut)
def revoke_remote_session(
    session_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("remote:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> RemoteSessionOut:
    tenant_id = ctx.require_tenant_id()
    session = db.execute(
        select(RemoteSession).where(
            RemoteSession.id == session_id,
            RemoteSession.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("Sesión remota no encontrada.", code="REMOTE_SESSION_NOT_FOUND")

    session.status = "revoked"
    session.ended_at = datetime.now(timezone.utc)
    session.revoked_by_user_id = ctx.user_id
    session.launch_url = None

    record_audit(
        db,
        action="remote.session_revoked",
        resource_type="remote_session",
        resource_id=session.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.flush()
    db.refresh(session)
    result = RemoteSessionOut.model_validate(session)
    db.commit()
    return result


# =============================================================================
# Agent Consent Endpoints (Ed25519 + Anti-Replay) — endpoint user decides
# =============================================================================


def _is_expired(session: RemoteSession, now: datetime) -> bool:
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= now


@agent_router.post("/poll", response_model=list[RemoteConsentPromptOut])
async def poll_consent_requests(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> list[RemoteConsentPromptOut]:
    device, _, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    sessions = db.execute(
        select(RemoteSession)
        .where(
            RemoteSession.tenant_id == device.tenant_id,
            RemoteSession.device_id == device.id,
            RemoteSession.status == "awaiting_consent",
        )
        .order_by(RemoteSession.created_at.asc())
        .limit(5)
    ).scalars()
    return [
        RemoteConsentPromptOut(session_id=s.id, mode=s.mode, reason=s.reason)
        for s in sessions
        if not _is_expired(s, now)
    ]


@agent_router.post("/{session_id}/consent", response_model=RemoteSessionOut)
async def report_endpoint_consent(
    session_id: uuid.UUID,
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> RemoteSessionOut:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        payload = RemoteSessionConsentRequest.model_validate_json(raw_body)
    except ValueError as exc:
        raise DomainError("Payload de consentimiento inválido.", code="INVALID_CONSENT") from exc

    session = db.execute(
        select(RemoteSession).where(
            RemoteSession.id == session_id,
            RemoteSession.tenant_id == device.tenant_id,
            RemoteSession.device_id == device.id,
        )
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("Sesión remota no encontrada.", code="REMOTE_SESSION_NOT_FOUND")
    if session.status != "awaiting_consent" or _is_expired(session, now):
        raise DomainError("La sesión no está esperando consentimiento.", code="INVALID_SESSION_STATE")

    if payload.approved:
        expires_at = session.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        launch = MeshCentralAdapter().create_session_launch(
            session_id=str(session.id),
            tenant_id=str(device.tenant_id),
            device_id=str(device.id),
            technician_id=str(session.technician_user_id),
            mode=session.mode,
            ttl_seconds=max(60, int((expires_at - now).total_seconds())),
        )
        session.status = "active"
        session.consent_granted_at = now
        session.started_at = now
        session.launch_url = launch.launch_url
        session.provider_configured = launch.provider_configured
    else:
        session.status = "denied"
        session.ended_at = now

    record_audit(
        db,
        action="remote.consent_responded",
        resource_type="remote_session",
        resource_id=session.id,
        tenant_id=device.tenant_id,
        actor_type="agent",
        actor_id=device.id,
        outcome="success" if payload.approved else "denied",
        ip_address=_client_ip(request),
        metadata={"approved": payload.approved},
    )
    db.flush()
    db.refresh(session)
    result = RemoteSessionOut.model_validate(session)
    db.commit()
    return result
