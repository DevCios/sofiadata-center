from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.departments.models import Department
from rmm_core.modules.devices.crypto import parse_ed25519_public_key, verify_agent_signature
from rmm_core.modules.devices.models import Device, EnrollmentToken
from rmm_core.modules.devices.schemas import (
    AgentEnrollRequest,
    AgentEnrollResponse,
    AgentHeartbeatRequest,
    AgentHeartbeatResponse,
    DeviceOut,
    DeviceUpdate,
    EnrollmentTokenCreate,
    EnrollmentTokenCreatedOut,
    EnrollmentTokenOut,
)
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.sites.models import Site
from rmm_core.shared import job_signing
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import (
    AuthenticationError,
    ConflictError,
    DomainError,
    NotFoundError,
    RateLimitError,
)
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.rate_limit import get_state_store
from rmm_core.shared.rls import apply_rls_context
from rmm_core.shared.security import SecurityContext


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

router = APIRouter(tags=["Devices & Endpoint Agent"])

HEARTBEAT_INTERVAL_SECONDS = 30
OFFLINE_THRESHOLD_SECONDS = 120
AGENT_TIMESTAMP_SKEW_SECONDS = 60


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _compute_effective_status(device: Device, now: datetime) -> str:
    if device.revoked_at is not None or device.status == "revoked":
        return "revoked"
    if device.last_seen_at is None:
        return "offline"
    last_seen = (
        device.last_seen_at
        if device.last_seen_at.tzinfo is not None
        else device.last_seen_at.replace(tzinfo=timezone.utc)
    )
    if (now - last_seen).total_seconds() > OFFLINE_THRESHOLD_SECONDS:
        return "offline"
    return "online"


def _to_device_out(device: Device, now: datetime | None = None) -> DeviceOut:
    current = now or datetime.now(timezone.utc)
    out = DeviceOut.model_validate(device)
    out.status = _compute_effective_status(device, current)
    return out


# =============================================================================
# Admin Endpoints — Enrollment Tokens (Tenant-Scoped + RBAC + RLS)
# =============================================================================


@router.get("/enrollment-tokens", response_model=PaginatedResponse[EnrollmentTokenOut])
def list_enrollment_tokens(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("devices:enroll", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EnrollmentTokenOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(EnrollmentToken).where(EnrollmentToken.tenant_id == tenant_id)
    count_stmt = (
        select(func.count())
        .select_from(EnrollmentToken)
        .where(EnrollmentToken.tenant_id == tenant_id)
    )
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(EnrollmentToken.created_at.desc())
            .offset(params.offset)
            .limit(params.page_size)
        ).scalars()
    )
    return build_paginated([EnrollmentTokenOut.model_validate(r) for r in rows], total, params)


@router.post(
    "/enrollment-tokens",
    response_model=EnrollmentTokenCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
def create_enrollment_token(
    payload: EnrollmentTokenCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("devices:enroll", require_tenant=True)),
    db: Session = Depends(get_db),
) -> EnrollmentTokenCreatedOut:
    tenant_id = ctx.require_tenant_id()

    if payload.site_id is not None:
        site = db.execute(
            select(Site).where(
                Site.id == payload.site_id,
                Site.tenant_id == tenant_id,
                Site.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if site is None:
            raise NotFoundError("Sucursal no encontrada en el tenant.", code="SITE_NOT_FOUND")

    if payload.department_id is not None:
        dept = db.execute(
            select(Department).where(
                Department.id == payload.department_id,
                Department.tenant_id == tenant_id,
                Department.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Departamento no encontrado en el tenant.", code="DEPT_NOT_FOUND")

    raw_token = f"enr_{secrets.token_urlsafe(32)}"
    token_obj = EnrollmentToken(
        tenant_id=tenant_id,
        site_id=payload.site_id,
        department_id=payload.department_id,
        name=payload.name.strip(),
        token_hash=_sha256_hex(raw_token),
        token_prefix=raw_token[:12],
        max_uses=payload.max_uses,
        uses_count=0,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours),
        created_by_user_id=ctx.user_id,
    )
    db.add(token_obj)
    db.flush()

    record_audit(
        db,
        action="device.enrollment_token_created",
        resource_type="enrollment_token",
        resource_id=token_obj.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={
            "name": token_obj.name,
            "max_uses": token_obj.max_uses,
            "expires_at": token_obj.expires_at.isoformat(),
        },
    )
    db.flush()
    db.refresh(token_obj)
    out = EnrollmentTokenCreatedOut(
        **EnrollmentTokenOut.model_validate(token_obj).model_dump(),
        raw_token=raw_token,
    )
    db.commit()
    return out


@router.delete("/enrollment-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_enrollment_token(
    token_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("devices:enroll", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    token_obj = db.execute(
        select(EnrollmentToken).where(
            EnrollmentToken.id == token_id,
            EnrollmentToken.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if token_obj is None:
        raise NotFoundError("Token de enrolamiento no encontrado.", code="ENROLLMENT_TOKEN_NOT_FOUND")

    token_obj.revoked_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="device.enrollment_token_revoked",
        resource_type="enrollment_token",
        resource_id=token_obj.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.commit()


# =============================================================================
# Admin Endpoints — Devices Inventory & Revocation (Tenant-Scoped + RBAC + RLS)
# =============================================================================


@router.get("/devices", response_model=PaginatedResponse[DeviceOut])
def list_devices(
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=100),
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: SecurityContext = Depends(require_permission("devices:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[DeviceOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(Device).where(Device.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(Device).where(Device.tenant_id == tenant_id)

    if ctx.allowed_site_ids is not None:
        stmt = stmt.where(Device.site_id.in_(ctx.allowed_site_ids))
        count_stmt = count_stmt.where(Device.site_id.in_(ctx.allowed_site_ids))

    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Device.hostname.ilike(like))
        count_stmt = count_stmt.where(Device.hostname.ilike(like))

    now = datetime.now(timezone.utc)
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(Device.created_at.desc()).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    items = [_to_device_out(r, now) for r in rows]
    if status_filter:
        items = [item for item in items if item.status == status_filter]
        total = len(items)
    return build_paginated(items, total, params)


@router.get("/devices/{device_id}", response_model=DeviceOut)
def get_device(
    device_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("devices:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeviceOut:
    tenant_id = ctx.require_tenant_id()
    device = db.execute(
        select(Device).where(Device.id == device_id, Device.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")
    if ctx.allowed_site_ids is not None and device.site_id not in ctx.allowed_site_ids:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")
    return _to_device_out(device)


@router.patch("/devices/{device_id}", response_model=DeviceOut)
def update_device(
    device_id: uuid.UUID,
    payload: DeviceUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("devices:update", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeviceOut:
    tenant_id = ctx.require_tenant_id()
    device = db.execute(
        select(Device).where(Device.id == device_id, Device.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")

    updates = payload.model_dump(exclude_unset=True)
    if "site_id" in updates and updates["site_id"] is not None:
        site = db.execute(
            select(Site).where(
                Site.id == updates["site_id"],
                Site.tenant_id == tenant_id,
                Site.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if site is None:
            raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")

    if "department_id" in updates and updates["department_id"] is not None:
        dept = db.execute(
            select(Department).where(
                Department.id == updates["department_id"],
                Department.tenant_id == tenant_id,
                Department.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Departamento no encontrado.", code="DEPT_NOT_FOUND")

    for field_name, value in updates.items():
        setattr(device, field_name, value)

    record_audit(
        db,
        action="device.updated",
        resource_type="device",
        resource_id=device.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.flush()
    db.refresh(device)
    result = _to_device_out(device)
    db.commit()
    return result


@router.post("/devices/{device_id}/revoke", response_model=DeviceOut)
def revoke_device(
    device_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("devices:revoke", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeviceOut:
    tenant_id = ctx.require_tenant_id()
    device = db.execute(
        select(Device).where(Device.id == device_id, Device.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")

    device.status = "revoked"
    device.revoked_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="device.revoked",
        resource_type="device",
        resource_id=device.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"hostname": device.hostname, "key_fingerprint": device.key_fingerprint},
    )
    db.flush()
    db.refresh(device)
    result = _to_device_out(device)
    db.commit()
    return result


# =============================================================================
# Agent Protocol Endpoints (Cryptographic Auth — Zero Trust on Client Tenant)
# =============================================================================


@router.post(
    "/agent/enroll",
    response_model=AgentEnrollResponse,
    status_code=status.HTTP_201_CREATED,
)
def agent_enroll(
    payload: AgentEnrollRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AgentEnrollResponse:
    ip = _client_ip(request) or "unknown"
    if not get_state_store().check_rate_limit(f"agent_enroll:{ip}", limit=20, window_seconds=300):
        raise RateLimitError("Demasiados intentos de enrolamiento. Intente más tarde.")

    try:
        _, fingerprint = parse_ed25519_public_key(payload.public_key_ed25519)
    except ValueError as exc:
        raise DomainError(str(exc), code="INVALID_PUBLIC_KEY") from exc

    # Lookup token under platform scope; tenant_id is ALWAYS derived from the DB token record
    apply_rls_context(db, tenant_id=None, is_platform_scope=True)
    token_hash = _sha256_hex(payload.enrollment_token.strip())
    token_obj = db.execute(
        select(EnrollmentToken).where(EnrollmentToken.token_hash == token_hash)
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    if token_obj is None:
        record_audit(
            db,
            action="device.enroll_rejected",
            resource_type="enrollment_token",
            actor_type="agent",
            outcome="denied",
            ip_address=ip,
            metadata={"reason": "invalid_token", "hostname": payload.hostname},
        )
        db.commit()
        raise AuthenticationError("Token de enrolamiento inválido o no autorizado.", code="INVALID_ENROLLMENT_TOKEN")

    expires_at = (
        token_obj.expires_at
        if token_obj.expires_at.tzinfo is not None
        else token_obj.expires_at.replace(tzinfo=timezone.utc)
    )
    if token_obj.revoked_at is not None or expires_at <= now or token_obj.uses_count >= token_obj.max_uses:
        record_audit(
            db,
            action="device.enroll_rejected",
            resource_type="enrollment_token",
            resource_id=token_obj.id,
            tenant_id=token_obj.tenant_id,
            actor_type="agent",
            outcome="denied",
            ip_address=ip,
            metadata={"reason": "expired_revoked_or_exhausted", "hostname": payload.hostname},
        )
        db.commit()
        raise AuthenticationError("Token de enrolamiento expirado, revocado o agotado.", code="ENROLLMENT_TOKEN_UNUSABLE")

    existing_key = db.execute(
        select(Device.id).where(Device.key_fingerprint == fingerprint)
    ).scalar_one_or_none()
    if existing_key is not None:
        raise ConflictError("La clave pública del dispositivo ya se encuentra registrada.", code="DEVICE_KEY_EXISTS")

    # Lock transaction to the derived tenant_id before inserting device
    tenant_id = token_obj.tenant_id
    apply_rls_context(db, tenant_id=tenant_id, is_platform_scope=False)

    device = Device(
        tenant_id=tenant_id,
        site_id=token_obj.site_id,
        department_id=token_obj.department_id,
        hostname=payload.hostname.strip(),
        os_family=payload.os_family,
        os_version=payload.os_version.strip(),
        arch=payload.arch.strip(),
        agent_version=payload.agent_version.strip(),
        status="online",
        public_key_ed25519=payload.public_key_ed25519.strip(),
        key_fingerprint=fingerprint,
        last_ip=ip,
        last_seen_at=now,
    )
    db.add(device)
    token_obj.uses_count += 1
    db.flush()

    record_audit(
        db,
        action="device.enrolled",
        resource_type="device",
        resource_id=device.id,
        tenant_id=tenant_id,
        actor_type="agent",
        actor_id=device.id,
        ip_address=ip,
        metadata={
            "hostname": device.hostname,
            "os_family": device.os_family,
            "agent_version": device.agent_version,
            "token_id": str(token_obj.id),
        },
    )
    db.flush()
    response = AgentEnrollResponse(
        device_id=device.id,
        tenant_id=tenant_id,
        heartbeat_interval_seconds=HEARTBEAT_INTERVAL_SECONDS,
        key_fingerprint=fingerprint,
        job_signing_public_key=job_signing.public_key_b64(),
    )
    db.commit()
    return response


@router.post("/agent/heartbeat", response_model=AgentHeartbeatResponse)
async def agent_heartbeat(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> AgentHeartbeatResponse:
    if not (x_device_id and x_timestamp and x_nonce and x_signature):
        raise AuthenticationError(
            "Encabezados criptográficos del agente incompletos.",
            code="AGENT_HEADERS_MISSING",
        )

    try:
        device_uuid = uuid.UUID(x_device_id.strip())
    except ValueError as exc:
        raise AuthenticationError("X-Device-ID inválido.", code="INVALID_DEVICE_ID") from exc

    try:
        ts_int = int(x_timestamp.strip())
    except ValueError as exc:
        raise AuthenticationError("X-Timestamp inválido.", code="INVALID_TIMESTAMP") from exc

    now = datetime.now(timezone.utc)
    if abs(int(now.timestamp()) - ts_int) > AGENT_TIMESTAMP_SKEW_SECONDS:
        raise AuthenticationError("Solicitud fuera de ventana de tiempo permitida.", code="TIMESTAMP_SKEW")

    store = get_state_store()
    if not store.check_rate_limit(f"agent_hb:{device_uuid}", limit=60, window_seconds=60):
        raise RateLimitError("Frecuencia máxima de heartbeats excedida.")

    if not store.register_nonce(str(device_uuid), x_nonce.strip(), ttl_seconds=120):
        raise AuthenticationError("Replay detectado (nonce reutilizado).", code="REPLAY_DETECTED")

    raw_body = await request.body()
    ip = _client_ip(request) or "unknown"

    # Resolve device & derived tenant_id strictly from DB
    apply_rls_context(db, tenant_id=None, is_platform_scope=True)
    device = db.execute(select(Device).where(Device.id == device_uuid)).scalar_one_or_none()
    if device is None:
        raise AuthenticationError("Dispositivo no registrado.", code="DEVICE_UNKNOWN")

    if device.revoked_at is not None or device.status == "revoked":
        record_audit(
            db,
            action="device.heartbeat_rejected_revoked",
            resource_type="device",
            resource_id=device.id,
            tenant_id=device.tenant_id,
            actor_type="agent",
            actor_id=device.id,
            outcome="denied",
            ip_address=ip,
        )
        db.commit()
        raise AuthenticationError("Identidad del dispositivo revocada.", code="DEVICE_REVOKED")

    if not verify_agent_signature(
        public_key_b64=device.public_key_ed25519,
        signature_b64=x_signature,
        method=request.method,
        path=request.url.path,
        timestamp=x_timestamp.strip(),
        nonce=x_nonce.strip(),
        body=raw_body,
    ):
        record_audit(
            db,
            action="device.heartbeat_rejected_signature",
            resource_type="device",
            resource_id=device.id,
            tenant_id=device.tenant_id,
            actor_type="agent",
            actor_id=device.id,
            outcome="denied",
            ip_address=ip,
        )
        db.commit()
        raise AuthenticationError("Firma criptográfica del agente inválida.", code="INVALID_SIGNATURE")

    try:
        hb = AgentHeartbeatRequest.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Payload de heartbeat inválido.", code="INVALID_HEARTBEAT_PAYLOAD") from exc

    # Scope transaction strictly to device.tenant_id before mutating
    apply_rls_context(db, tenant_id=device.tenant_id, is_platform_scope=False)
    if hb.hostname:
        device.hostname = hb.hostname.strip()
    if hb.os_version is not None:
        device.os_version = hb.os_version.strip()
    device.agent_version = hb.agent_version.strip()
    device.status = "online"
    device.last_ip = ip
    device.last_seen_at = now
    device.supervisor_status = {
        "uptime_seconds": hb.uptime_seconds,
        "components": [c.model_dump() for c in hb.components],
        "reported_at": now.isoformat(),
    }
    db.commit()

    return AgentHeartbeatResponse(
        status="ok",
        server_time=now,
        next_heartbeat_seconds=HEARTBEAT_INTERVAL_SECONDS,
    )
