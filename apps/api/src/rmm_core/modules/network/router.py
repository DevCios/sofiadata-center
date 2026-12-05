"""Network monitoring API (Stage 7 S7.1, ADR-0009)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.scope import ensure_site_allowed
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.models import Alert
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.modules.network.crypto import decrypt_secret, encrypt_secret
from rmm_core.modules.network.models import (
    NetworkCredential,
    NetworkDevice,
    NetworkProbe,
    NetworkSample,
)
from rmm_core.modules.network.schemas import (
    AgentNetworkConfigRequest,
    AgentNetworkConfigResponse,
    AgentNetworkSamplesRequest,
    AgentNetworkSamplesResponse,
    AgentNetworkTarget,
    AgentSnmpTarget,
    CredentialCreate,
    CredentialOut,
    NetworkDeviceCreate,
    NetworkDeviceDetailOut,
    NetworkDeviceOut,
    NetworkDeviceUpdate,
    NetworkSampleOut,
    ProbeCreate,
    ProbeOut,
)
from rmm_core.modules.network.service import (
    apply_sample,
    availability,
    config_etag,
    effective_status,
    probe_usable,
)
from rmm_core.modules.sites.models import Site
from rmm_core.shared import netprobe
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, ConflictError, DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Network Monitoring"])

# A probe clock may drift; never store a sample far in the future.
_MAX_SAMPLE_CLOCK_SKEW = timedelta(minutes=10)
# Samples older than this are stale and dropped.
_MAX_SAMPLE_AGE = timedelta(hours=1)


# --- Agent probe ----------------------------------------------------------------


def _probe_for_device(db: Session, device: Device) -> NetworkProbe | None:
    return db.execute(
        select(NetworkProbe).where(NetworkProbe.tenant_id == device.tenant_id, NetworkProbe.device_id == device.id)
    ).scalar_one_or_none()


@router.post("/agent/network/config", response_model=AgentNetworkConfigResponse)
async def agent_network_config(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> AgentNetworkConfigResponse:
    """Targets and SNMP credentials of the calling probe (only sent when they changed)."""
    device, raw_body, _ = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        body = AgentNetworkConfigRequest.model_validate_json(raw_body or b"{}")
    except Exception as exc:
        raise DomainError("Solicitud de configuración inválida.", code="INVALID_NETWORK_CONFIG_REQUEST") from exc

    probe = _probe_for_device(db, device)
    if probe is None or not probe.enabled:
        return AgentNetworkConfigResponse(enabled=False, changed=False, etag="", reason="not_a_probe")
    if not probe_usable(probe, device):
        return AgentNetworkConfigResponse(enabled=False, changed=False, etag="", reason="agent_too_old")

    rows = db.execute(
        select(NetworkDevice, NetworkCredential)
        .outerjoin(
            NetworkCredential,
            (NetworkCredential.id == NetworkDevice.credential_id)
            & (NetworkCredential.tenant_id == NetworkDevice.tenant_id),
        )
        .where(
            NetworkDevice.tenant_id == device.tenant_id,
            NetworkDevice.probe_id == probe.id,
            NetworkDevice.enabled.is_(True),
        )
        .order_by(NetworkDevice.id)
        .limit(netprobe.MAX_TARGETS_PER_PROBE)
    ).all()
    etag = config_etag(
        [
            (nd.id, nd.address, nd.kind, nd.poll_interval_seconds, cred.id if cred else None,
             cred.updated_at if cred else None)
            for nd, cred in rows
        ]
    )
    if body.etag and body.etag == etag:
        db.commit()
        return AgentNetworkConfigResponse(enabled=True, changed=False, etag=etag)

    targets = []
    for nd, cred in rows:
        snmp = None
        if cred is not None:
            secret = decrypt_secret(cred.secret_encrypted)
            snmp = AgentSnmpTarget(
                version=cred.snmp_version,
                community=str(secret.get("community", "")),
                username=cred.username,
                security_level=cred.security_level,
                auth_protocol=cred.auth_protocol,
                auth_password=str(secret.get("auth_password", "")),
                priv_protocol=cred.priv_protocol,
                priv_password=str(secret.get("priv_password", "")),
            )
        targets.append(
            AgentNetworkTarget(
                id=nd.id, address=nd.address, kind=nd.kind, interval_seconds=nd.poll_interval_seconds, snmp=snmp
            )
        )
    db.commit()
    return AgentNetworkConfigResponse(enabled=True, changed=True, etag=etag, targets=targets)


@router.post("/agent/network/samples", response_model=AgentNetworkSamplesResponse)
async def agent_network_samples(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> AgentNetworkSamplesResponse:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        body = AgentNetworkSamplesRequest.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Muestras de red inválidas.", code="INVALID_NETWORK_SAMPLES") from exc

    probe = _probe_for_device(db, device)
    if probe is None or not probe_usable(probe, device):
        raise AuthorizationError("Este equipo no es una sonda de red activa.", code="NOT_A_NETWORK_PROBE")

    wanted = {s.network_device_id for s in body.samples}
    owned = {
        nd.id: nd
        for nd in db.execute(
            select(NetworkDevice).where(
                NetworkDevice.tenant_id == device.tenant_id,
                NetworkDevice.probe_id == probe.id,
                NetworkDevice.enabled.is_(True),
                NetworkDevice.id.in_(wanted),
            )
        ).scalars()
    }
    accepted = rejected = triggered = resolved = 0
    for sample in sorted(body.samples, key=lambda s: s.collected_at):
        target = owned.get(sample.network_device_id)
        collected_at = sample.collected_at if sample.collected_at.tzinfo else sample.collected_at.replace(
            tzinfo=timezone.utc
        )
        # Only devices assigned to this probe, and only plausible timestamps.
        if target is None or collected_at > now + _MAX_SAMPLE_CLOCK_SKEW or collected_at < now - _MAX_SAMPLE_AGE:
            rejected += 1
            continue
        counts = apply_sample(db, target, probe, sample, min(collected_at, now), now)
        accepted += 1
        triggered += counts.triggered
        resolved += counts.resolved
    db.commit()
    return AgentNetworkSamplesResponse(
        accepted=accepted, rejected=rejected, alerts_triggered=triggered, alerts_resolved=resolved
    )


# --- Credentials ----------------------------------------------------------------


def _credential_out(cred: NetworkCredential, device_count: int) -> CredentialOut:
    out = CredentialOut.model_validate(cred)
    out.device_count = device_count
    return out


def _require_unrestricted(ctx: SecurityContext) -> None:
    # Credentials are shared by every site of the tenant.
    if ctx.allowed_site_ids is not None:
        raise AuthorizationError(
            "Las credenciales SNMP solo las gestiona un usuario sin restricción de sucursal.",
            code="NETWORK_CREDENTIALS_RESTRICTED",
        )


@router.get("/network/credentials", response_model=list[CredentialOut])
def list_credentials(
    ctx: SecurityContext = Depends(require_permission("network:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[CredentialOut]:
    tenant_id = ctx.require_tenant_id()
    usage = dict(
        db.execute(
            select(NetworkDevice.credential_id, func.count())
            .where(NetworkDevice.tenant_id == tenant_id, NetworkDevice.credential_id.isnot(None))
            .group_by(NetworkDevice.credential_id)
        ).all()
    )
    creds = db.execute(
        select(NetworkCredential).where(NetworkCredential.tenant_id == tenant_id).order_by(NetworkCredential.name)
    ).scalars()
    return [_credential_out(c, int(usage.get(c.id, 0))) for c in creds]


@router.post("/network/credentials", response_model=CredentialOut, status_code=status.HTTP_201_CREATED)
def create_credential(
    payload: CredentialCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> CredentialOut:
    tenant_id = ctx.require_tenant_id()
    _require_unrestricted(ctx)
    exists = db.execute(
        select(NetworkCredential.id).where(
            NetworkCredential.tenant_id == tenant_id, NetworkCredential.name == payload.name
        )
    ).first()
    if exists is not None:
        raise ConflictError("Ya existe una credencial con ese nombre.", code="NETWORK_CREDENTIAL_EXISTS")
    cred = NetworkCredential(
        tenant_id=tenant_id,
        name=payload.name,
        snmp_version=payload.snmp_version,
        username=payload.username,
        security_level=payload.security_level,
        auth_protocol=payload.auth_protocol,
        priv_protocol=payload.priv_protocol,
        secret_encrypted=encrypt_secret(payload.secret()),
        created_by_user_id=ctx.user_id,
    )
    db.add(cred)
    db.flush()
    record_audit(
        db,
        action="network.credential_created",
        resource_type="network_credential",
        resource_id=cred.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": cred.name, "snmp_version": cred.snmp_version},
    )
    db.refresh(cred)
    result = _credential_out(cred, 0)
    db.commit()
    return result


@router.delete("/network/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_credential(
    credential_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    _require_unrestricted(ctx)
    cred = _get_credential(db, tenant_id, credential_id)
    in_use = db.execute(
        select(NetworkDevice.id).where(NetworkDevice.tenant_id == tenant_id, NetworkDevice.credential_id == cred.id)
    ).first()
    if in_use is not None:
        raise ConflictError("La credencial está asignada a dispositivos de red.", code="NETWORK_CREDENTIAL_IN_USE")
    record_audit(
        db,
        action="network.credential_deleted",
        resource_type="network_credential",
        resource_id=cred.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": cred.name},
    )
    db.delete(cred)
    db.commit()


def _get_credential(db: Session, tenant_id: uuid.UUID, credential_id: uuid.UUID) -> NetworkCredential:
    cred = db.execute(
        select(NetworkCredential).where(
            NetworkCredential.id == credential_id, NetworkCredential.tenant_id == tenant_id
        )
    ).scalar_one_or_none()
    if cred is None:
        raise NotFoundError("Credencial SNMP no encontrada.", code="NETWORK_CREDENTIAL_NOT_FOUND")
    return cred


# --- Probes ---------------------------------------------------------------------


def _visible_sites(ctx: SecurityContext) -> list[uuid.UUID] | None:
    return None if ctx.allowed_site_ids is None else list(ctx.allowed_site_ids)


def _probe_out(probe: NetworkProbe, device: Device, site_name: str | None, target_count: int) -> ProbeOut:
    return ProbeOut(
        id=probe.id,
        tenant_id=probe.tenant_id,
        device_id=device.id,
        hostname=device.hostname,
        site_id=probe.site_id,
        site_name=site_name,
        enabled=probe.enabled,
        agent_version=device.agent_version,
        supported=probe_usable(probe, device),
        device_status=device.status,
        last_seen_at=device.last_seen_at,
        target_count=target_count,
        created_at=probe.created_at,
    )


@router.get("/network/probes", response_model=list[ProbeOut])
def list_probes(
    ctx: SecurityContext = Depends(require_permission("network:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[ProbeOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = (
        select(NetworkProbe, Device, Site.name)
        .join(Device, (Device.id == NetworkProbe.device_id) & (Device.tenant_id == NetworkProbe.tenant_id))
        .outerjoin(Site, Site.id == NetworkProbe.site_id)
        .where(NetworkProbe.tenant_id == tenant_id)
        .order_by(Device.hostname)
    )
    sites = _visible_sites(ctx)
    if sites is not None:
        stmt = stmt.where(NetworkProbe.site_id.in_(sites))
    counts = dict(
        db.execute(
            select(NetworkDevice.probe_id, func.count())
            .where(NetworkDevice.tenant_id == tenant_id, NetworkDevice.probe_id.isnot(None))
            .group_by(NetworkDevice.probe_id)
        ).all()
    )
    return [_probe_out(p, d, s, int(counts.get(p.id, 0))) for p, d, s in db.execute(stmt).all()]


@router.post("/network/probes", response_model=ProbeOut, status_code=status.HTTP_201_CREATED)
def create_probe(
    payload: ProbeCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ProbeOut:
    tenant_id = ctx.require_tenant_id()
    device = db.execute(
        select(Device).where(Device.id == payload.device_id, Device.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if device is None:
        raise NotFoundError("Dispositivo no encontrado.", code="DEVICE_NOT_FOUND")
    ensure_site_allowed(ctx, device.site_id)
    if device.revoked_at is not None or device.status == "revoked":
        raise DomainError("Un equipo revocado no puede ser sonda.", code="PROBE_DEVICE_REVOKED")
    if device.site_id is None:
        raise DomainError("Asigne primero el equipo a una sucursal.", code="PROBE_DEVICE_WITHOUT_SITE")
    if not netprobe.version_at_least(device.agent_version, netprobe.MIN_AGENT_VERSION):
        raise DomainError(
            f"La sonda necesita el agente {netprobe.MIN_AGENT_VERSION} o posterior "
            f"(el equipo tiene {device.agent_version}).",
            code="PROBE_AGENT_TOO_OLD",
        )
    if _probe_for_device(db, device) is not None:
        raise ConflictError("El equipo ya es una sonda.", code="PROBE_EXISTS")
    probe = NetworkProbe(
        tenant_id=tenant_id, device_id=device.id, site_id=device.site_id, created_by_user_id=ctx.user_id
    )
    db.add(probe)
    db.flush()
    record_audit(
        db,
        action="network.probe_created",
        resource_type="network_probe",
        resource_id=probe.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"device_id": str(device.id), "hostname": device.hostname},
    )
    db.refresh(probe)
    site_name = db.execute(select(Site.name).where(Site.id == probe.site_id)).scalar_one_or_none()
    result = _probe_out(probe, device, site_name, 0)
    db.commit()
    return result


@router.delete("/network/probes/{probe_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_probe(
    probe_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    probe = _get_probe(db, ctx, tenant_id, probe_id)
    in_use = db.execute(
        select(NetworkDevice.id).where(NetworkDevice.tenant_id == tenant_id, NetworkDevice.probe_id == probe.id)
    ).first()
    if in_use is not None:
        raise ConflictError(
            "La sonda tiene dispositivos asignados; reasígnelos antes de quitarla.", code="PROBE_IN_USE"
        )
    record_audit(
        db,
        action="network.probe_deleted",
        resource_type="network_probe",
        resource_id=probe.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"device_id": str(probe.device_id)},
    )
    db.delete(probe)
    db.commit()


def _get_probe(db: Session, ctx: SecurityContext, tenant_id: uuid.UUID, probe_id: uuid.UUID) -> NetworkProbe:
    probe = db.execute(
        select(NetworkProbe).where(NetworkProbe.id == probe_id, NetworkProbe.tenant_id == tenant_id)
    ).scalar_one_or_none()
    sites = _visible_sites(ctx)
    if probe is None or (sites is not None and probe.site_id not in sites):
        raise NotFoundError("Sonda no encontrada.", code="PROBE_NOT_FOUND")
    return probe


# --- Network devices ------------------------------------------------------------


def _device_rows(db: Session, ctx: SecurityContext, tenant_id: uuid.UUID):  # type: ignore[no-untyped-def]
    stmt = (
        select(NetworkDevice, NetworkProbe, Device, NetworkCredential.name, Site.name)
        .outerjoin(
            NetworkProbe,
            (NetworkProbe.id == NetworkDevice.probe_id) & (NetworkProbe.tenant_id == NetworkDevice.tenant_id),
        )
        .outerjoin(Device, (Device.id == NetworkProbe.device_id) & (Device.tenant_id == NetworkProbe.tenant_id))
        .outerjoin(
            NetworkCredential,
            (NetworkCredential.id == NetworkDevice.credential_id)
            & (NetworkCredential.tenant_id == NetworkDevice.tenant_id),
        )
        .outerjoin(Site, Site.id == NetworkDevice.site_id)
        .where(NetworkDevice.tenant_id == tenant_id)
    )
    sites = _visible_sites(ctx)
    if sites is not None:
        stmt = stmt.where(NetworkDevice.site_id.in_(sites))
    return stmt


def _open_alert_counts(db: Session, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    return {
        k: int(v)
        for k, v in db.execute(
            select(Alert.network_device_id, func.count())
            .where(
                Alert.tenant_id == tenant_id,
                Alert.network_device_id.in_(ids),
                Alert.status.in_(("open", "acknowledged")),
            )
            .group_by(Alert.network_device_id)
        ).all()
        if k is not None
    }


def _device_out(
    nd: NetworkDevice,
    probe: NetworkProbe | None,
    probe_device: Device | None,
    credential_name: str | None,
    site_name: str | None,
    open_alerts: int,
    now: datetime,
) -> NetworkDeviceOut:
    return NetworkDeviceOut(
        id=nd.id,
        tenant_id=nd.tenant_id,
        site_id=nd.site_id,
        site_name=site_name,
        name=nd.name,
        address=nd.address,
        kind=nd.kind,
        credential_id=nd.credential_id,
        credential_name=credential_name,
        probe_id=nd.probe_id,
        probe_hostname=probe_device.hostname if probe_device else None,
        poll_interval_seconds=nd.poll_interval_seconds,
        enabled=nd.enabled,
        status=nd.status,
        effective_status=effective_status(nd, probe, probe_device, now),
        last_polled_at=nd.last_polled_at,
        last_up_at=nd.last_up_at,
        latency_ms=nd.latency_ms,
        sys_name=nd.sys_name,
        uptime_seconds=nd.uptime_seconds,
        open_alerts=open_alerts,
        created_at=nd.created_at,
    )


@router.get("/network/devices", response_model=list[NetworkDeviceOut])
def list_network_devices(
    site_id: uuid.UUID | None = None,
    ctx: SecurityContext = Depends(require_permission("network:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[NetworkDeviceOut]:
    tenant_id = ctx.require_tenant_id()
    if site_id is not None:
        ensure_site_allowed(ctx, site_id)
    stmt = _device_rows(db, ctx, tenant_id).order_by(NetworkDevice.name)
    if site_id is not None:
        stmt = stmt.where(NetworkDevice.site_id == site_id)
    rows = db.execute(stmt).all()
    alerts = _open_alert_counts(db, tenant_id, [r[0].id for r in rows])
    now = datetime.now(timezone.utc)
    return [_device_out(nd, p, d, c, s, alerts.get(nd.id, 0), now) for nd, p, d, c, s in rows]


def _check_links(
    db: Session,
    tenant_id: uuid.UUID,
    site_id: uuid.UUID,
    credential_id: uuid.UUID | None,
    probe_id: uuid.UUID | None,
) -> None:
    site = db.execute(select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id)).first()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
    if credential_id is not None:
        _get_credential(db, tenant_id, credential_id)
    if probe_id is not None:
        probe_site = db.execute(
            select(NetworkProbe.site_id).where(NetworkProbe.id == probe_id, NetworkProbe.tenant_id == tenant_id)
        ).scalar_one_or_none()
        if probe_site is None:
            raise NotFoundError("Sonda no encontrada.", code="PROBE_NOT_FOUND")
        if probe_site != site_id:
            raise DomainError(
                "La sonda debe pertenecer a la misma sucursal que el dispositivo.", code="PROBE_OTHER_SITE"
            )
    count = db.execute(
        select(func.count()).select_from(NetworkDevice).where(
            NetworkDevice.tenant_id == tenant_id, NetworkDevice.probe_id == probe_id
        )
    ).scalar_one() if probe_id is not None else 0
    if count >= netprobe.MAX_TARGETS_PER_PROBE:
        raise DomainError(
            f"Una sonda admite como máximo {netprobe.MAX_TARGETS_PER_PROBE} dispositivos.", code="PROBE_FULL"
        )


def _ensure_unique_address(
    db: Session, tenant_id: uuid.UUID, site_id: uuid.UUID, address: str, exclude: uuid.UUID | None = None
) -> None:
    stmt = select(NetworkDevice.id).where(
        NetworkDevice.tenant_id == tenant_id, NetworkDevice.site_id == site_id, NetworkDevice.address == address
    )
    if exclude is not None:
        stmt = stmt.where(NetworkDevice.id != exclude)
    if db.execute(stmt).first() is not None:
        raise ConflictError("Ya existe un dispositivo con esa dirección en la sucursal.", code="NETWORK_DEVICE_EXISTS")


@router.post("/network/devices", response_model=NetworkDeviceOut, status_code=status.HTTP_201_CREATED)
def create_network_device(
    payload: NetworkDeviceCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> NetworkDeviceOut:
    tenant_id = ctx.require_tenant_id()
    ensure_site_allowed(ctx, payload.site_id)
    _check_links(db, tenant_id, payload.site_id, payload.credential_id, payload.probe_id)
    _ensure_unique_address(db, tenant_id, payload.site_id, payload.address)
    nd = NetworkDevice(
        tenant_id=tenant_id,
        site_id=payload.site_id,
        name=payload.name,
        address=payload.address,
        kind=payload.kind,
        credential_id=payload.credential_id,
        probe_id=payload.probe_id,
        poll_interval_seconds=payload.poll_interval_seconds,
        created_by_user_id=ctx.user_id,
    )
    db.add(nd)
    db.flush()
    record_audit(
        db,
        action="network.device_created",
        resource_type="network_device",
        resource_id=nd.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": nd.name, "address": nd.address, "kind": nd.kind},
    )
    result = _load_device_out(db, ctx, tenant_id, nd.id)
    db.commit()
    return result


def _load_row(db: Session, ctx: SecurityContext, tenant_id: uuid.UUID, device_id: uuid.UUID):  # type: ignore[no-untyped-def]
    row = db.execute(_device_rows(db, ctx, tenant_id).where(NetworkDevice.id == device_id)).first()
    if row is None:
        raise NotFoundError("Dispositivo de red no encontrado.", code="NETWORK_DEVICE_NOT_FOUND")
    return row


def _load_device_out(db: Session, ctx: SecurityContext, tenant_id: uuid.UUID, device_id: uuid.UUID) -> NetworkDeviceOut:
    nd, p, d, c, s = _load_row(db, ctx, tenant_id, device_id)
    alerts = _open_alert_counts(db, tenant_id, [nd.id])
    return _device_out(nd, p, d, c, s, alerts.get(nd.id, 0), datetime.now(timezone.utc))


@router.get("/network/devices/{device_id}", response_model=NetworkDeviceDetailOut)
def get_network_device(
    device_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("network:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> NetworkDeviceDetailOut:
    tenant_id = ctx.require_tenant_id()
    nd, p, d, c, s = _load_row(db, ctx, tenant_id, device_id)
    now = datetime.now(timezone.utc)
    alerts = _open_alert_counts(db, tenant_id, [nd.id])
    base = _device_out(nd, p, d, c, s, alerts.get(nd.id, 0), now)
    samples = list(
        db.execute(
            select(NetworkSample).where(
                NetworkSample.tenant_id == tenant_id,
                NetworkSample.network_device_id == nd.id,
                NetworkSample.collected_at >= now - timedelta(hours=24),
            )
        ).scalars()
    )
    return NetworkDeviceDetailOut(
        **base.model_dump(),
        sys_descr=nd.sys_descr,
        interfaces=nd.interfaces,
        supplies=nd.supplies,
        ups=nd.ups,
        last_error=nd.last_error,
        availability_24h=availability(samples),
    )


@router.get("/network/devices/{device_id}/samples", response_model=list[NetworkSampleOut])
def list_network_samples(
    device_id: uuid.UUID,
    hours: int = Query(default=24, ge=1, le=168),
    ctx: SecurityContext = Depends(require_permission("network:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[NetworkSampleOut]:
    tenant_id = ctx.require_tenant_id()
    nd = _load_row(db, ctx, tenant_id, device_id)[0]
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    rows = db.execute(
        select(NetworkSample)
        .where(
            NetworkSample.tenant_id == tenant_id,
            NetworkSample.network_device_id == nd.id,
            NetworkSample.collected_at >= since,
        )
        .order_by(NetworkSample.collected_at)
        .limit(5000)
    ).scalars()
    return [NetworkSampleOut.model_validate(r) for r in rows]


@router.patch("/network/devices/{device_id}", response_model=NetworkDeviceOut)
def update_network_device(
    device_id: uuid.UUID,
    payload: NetworkDeviceUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> NetworkDeviceOut:
    tenant_id = ctx.require_tenant_id()
    nd = _load_row(db, ctx, tenant_id, device_id)[0]
    changes = payload.model_dump(exclude_unset=True)
    credential_id = changes.get("credential_id", nd.credential_id)
    probe_id = changes.get("probe_id", nd.probe_id)
    if "credential_id" in changes or "probe_id" in changes:
        _check_links(db, tenant_id, nd.site_id, credential_id, probe_id if probe_id != nd.probe_id else None)
    if "address" in changes and changes["address"] is not None:
        _ensure_unique_address(db, tenant_id, nd.site_id, changes["address"], exclude=nd.id)
    for field, value in changes.items():
        if value is None and field not in ("credential_id", "probe_id"):
            continue
        setattr(nd, field, value)
    record_audit(
        db,
        action="network.device_updated",
        resource_type="network_device",
        resource_id=nd.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"fields": sorted(changes)},
    )
    db.flush()
    result = _load_device_out(db, ctx, tenant_id, nd.id)
    db.commit()
    return result


@router.delete("/network/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_network_device(
    device_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("network:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    nd = _load_row(db, ctx, tenant_id, device_id)[0]
    record_audit(
        db,
        action="network.device_deleted",
        resource_type="network_device",
        resource_id=nd.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": nd.name, "address": nd.address},
    )
    db.delete(nd)
    db.commit()
