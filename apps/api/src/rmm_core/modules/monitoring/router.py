from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import Select, column, desc, func, or_, select, table
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.devices.crypto import verify_agent_signature
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.router import AGENT_TIMESTAMP_SKEW_SECONDS
from rmm_core.modules.devices.scope import apply_device_scope, get_scoped_device, visible_device_ids
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.integrations.zabbix_adapter import ZabbixAgent2Adapter
from rmm_core.modules.monitoring.evaluator import evaluate_metric_alerts
from rmm_core.modules.monitoring.models import Alert, DeviceInventory, DeviceMetricSample
from rmm_core.modules.monitoring.schemas import (
    AgentInventoryRequest,
    AgentMetricsRequest,
    AgentMetricsResponse,
    AlertOut,
    CriticalDeviceOut,
    DeviceInventoryOut,
    DeviceMetricSampleOut,
)
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import (
    AuthenticationError,
    DomainError,
    NotFoundError,
    RateLimitError,
)
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.rate_limit import get_state_store
from rmm_core.shared.rls import apply_rls_context
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Inventory, Monitoring & Alerts"])
_zabbix_adapter = ZabbixAgent2Adapter()


async def _authenticate_agent_request(
    request: Request,
    db: Session,
    x_device_id: str | None,
    x_timestamp: str | None,
    x_nonce: str | None,
    x_signature: str | None,
) -> tuple[Device, bytes, datetime]:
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
    if not store.check_rate_limit(f"agent_tel:{device_uuid}", limit=120, window_seconds=60):
        raise RateLimitError("Frecuencia máxima de telemetría excedida.")

    if not store.register_nonce(str(device_uuid), x_nonce.strip(), ttl_seconds=120):
        raise AuthenticationError("Replay detectado (nonce reutilizado).", code="REPLAY_DETECTED")

    raw_body = await request.body()
    apply_rls_context(db, tenant_id=None, is_platform_scope=True)
    device = db.execute(select(Device).where(Device.id == device_uuid)).scalar_one_or_none()
    if device is None:
        raise AuthenticationError("Dispositivo no registrado.", code="DEVICE_UNKNOWN")

    if device.revoked_at is not None or device.status == "revoked":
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
        raise AuthenticationError("Firma criptográfica del agente inválida.", code="INVALID_SIGNATURE")

    # Lock transaction to derived device.tenant_id before any read/write
    apply_rls_context(db, tenant_id=device.tenant_id, is_platform_scope=False)
    return device, raw_body, now


# =============================================================================
# Agent Telemetry Ingestion Endpoints (Ed25519 + Anti-Replay + RLS)
# =============================================================================


@router.post("/agent/inventory", response_model=DeviceInventoryOut)
async def ingest_agent_inventory(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> DeviceInventoryOut:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        payload = AgentInventoryRequest.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Payload de inventario inválido.", code="INVALID_INVENTORY_PAYLOAD") from exc

    inv = db.execute(
        select(DeviceInventory).where(
            DeviceInventory.tenant_id == device.tenant_id,
            DeviceInventory.device_id == device.id,
        )
    ).scalar_one_or_none()

    collected_at = payload.collected_at or now
    software = [item.model_dump() for item in payload.software]
    if inv is None:
        inv = DeviceInventory(
            tenant_id=device.tenant_id,
            device_id=device.id,
            hardware=payload.hardware,
            software=software,
            services=payload.services,
            processes=payload.processes,
            windows_events=payload.windows_events,
            collected_at=collected_at,
        )
        db.add(inv)
    else:
        inv.hardware = payload.hardware
        inv.software = software
        inv.services = payload.services
        inv.processes = payload.processes
        inv.windows_events = payload.windows_events
        inv.collected_at = collected_at

    db.flush()
    db.refresh(inv)
    result = DeviceInventoryOut.model_validate(inv)
    db.commit()
    return result


@router.post("/agent/metrics", response_model=AgentMetricsResponse)
async def ingest_agent_metrics(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> AgentMetricsResponse:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        payload = AgentMetricsRequest.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Payload de métricas inválido.", code="INVALID_METRICS_PAYLOAD") from exc

    collected_at = payload.collected_at or now

    if payload.source == "zabbix_agent2" and payload.zabbix_items:
        norm = _zabbix_adapter.normalize_items(payload.zabbix_items)
        sample = DeviceMetricSample(
            tenant_id=device.tenant_id,
            device_id=device.id,
            source=norm.source,
            cpu_percent=norm.cpu_percent,
            ram_percent=norm.ram_percent,
            disk_percent=norm.disk_percent,
            net_rx_bytes=norm.net_rx_bytes,
            net_tx_bytes=norm.net_tx_bytes,
            process_count=norm.process_count,
            service_down_count=norm.service_down_count,
            critical_events_count=norm.critical_events_count,
            raw_metrics=norm.raw_metrics,
            collected_at=collected_at,
        )
    else:
        sample = DeviceMetricSample(
            tenant_id=device.tenant_id,
            device_id=device.id,
            source=payload.source,
            cpu_percent=payload.cpu_percent,
            ram_percent=payload.ram_percent,
            disk_percent=payload.disk_percent,
            net_rx_bytes=payload.net_rx_bytes,
            net_tx_bytes=payload.net_tx_bytes,
            process_count=payload.process_count,
            service_down_count=payload.service_down_count,
            critical_events_count=payload.critical_events_count,
            raw_metrics=payload.zabbix_items or {},
            collected_at=collected_at,
        )

    db.add(sample)
    db.flush()

    triggered, resolved = evaluate_metric_alerts(
        db,
        tenant_id=device.tenant_id,
        device_id=device.id,
        hostname=device.hostname,
        sample=sample,
    )
    sample_id = sample.id
    db.commit()

    return AgentMetricsResponse(
        status="ok",
        sample_id=sample_id,
        alerts_triggered=triggered,
        alerts_resolved=resolved,
    )


# =============================================================================
# Console Query & Alert Management Endpoints (JWT + RBAC + RLS)
# =============================================================================


@router.get("/devices/{device_id}/inventory", response_model=DeviceInventoryOut)
def get_device_inventory(
    device_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("monitoring:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeviceInventoryOut:
    tenant_id = ctx.require_tenant_id()
    get_scoped_device(db, ctx, device_id)
    inv = db.execute(
        select(DeviceInventory).where(
            DeviceInventory.tenant_id == tenant_id,
            DeviceInventory.device_id == device_id,
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("Inventario no disponible para este dispositivo.", code="INVENTORY_NOT_FOUND")
    return DeviceInventoryOut.model_validate(inv)


@router.get("/devices/{device_id}/metrics", response_model=list[DeviceMetricSampleOut])
def list_device_metrics(
    device_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=500),
    ctx: SecurityContext = Depends(require_permission("monitoring:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[DeviceMetricSampleOut]:
    tenant_id = ctx.require_tenant_id()
    get_scoped_device(db, ctx, device_id)

    rows = list(
        db.execute(
            select(DeviceMetricSample)
            .where(
                DeviceMetricSample.tenant_id == tenant_id,
                DeviceMetricSample.device_id == device_id,
            )
            .order_by(desc(DeviceMetricSample.collected_at))
            .limit(limit)
        ).scalars()
    )
    return [DeviceMetricSampleOut.model_validate(r) for r in rows]


@router.get("/monitoring/critical-devices", response_model=list[CriticalDeviceOut])
def list_critical_devices(
    ctx: SecurityContext = Depends(require_permission("monitoring:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[CriticalDeviceOut]:
    tenant_id = ctx.require_tenant_id()
    devices = list(
        db.execute(
            apply_device_scope(select(Device).where(Device.tenant_id == tenant_id), ctx, Device.id)
        ).scalars()
    )
    critical: list[CriticalDeviceOut] = []
    for dev in devices:
        latest = db.execute(
            select(DeviceMetricSample)
            .where(
                DeviceMetricSample.tenant_id == tenant_id,
                DeviceMetricSample.device_id == dev.id,
            )
            .order_by(desc(DeviceMetricSample.collected_at))
            .limit(1)
        ).scalar_one_or_none()
        if latest is None:
            continue
        open_alerts = int(
            db.execute(
                select(func.count())
                .select_from(Alert)
                .where(
                    Alert.tenant_id == tenant_id,
                    Alert.device_id == dev.id,
                    Alert.status.in_(("open", "acknowledged")),
                )
            ).scalar_one()
        )
        if (
            latest.cpu_percent >= 80.0
            or latest.ram_percent >= 85.0
            or latest.disk_percent >= 80.0
            or open_alerts > 0
        ):
            critical.append(
                CriticalDeviceOut(
                    device_id=dev.id,
                    hostname=dev.hostname,
                    status=dev.status,
                    cpu_percent=latest.cpu_percent,
                    ram_percent=latest.ram_percent,
                    disk_percent=latest.disk_percent,
                    open_alerts_count=open_alerts,
                    collected_at=latest.collected_at,
                )
            )
    return critical


# Network devices (S7.1) are referenced as a bare table so monitoring does not
# import the network module, which itself depends on monitoring for alerts.
_network_devices = table("network_devices", column("id"), column("site_id"))

StmtT = TypeVar("StmtT", bound=Select[Any])


def _apply_alert_scope(stmt: StmtT, ctx: SecurityContext) -> StmtT:
    """Alerts of visible devices, or of network devices in the user's sites."""
    if ctx.allowed_site_ids is None:
        return stmt
    visible_devices = visible_device_ids(ctx)
    device_clause = (
        Alert.device_id.in_(visible_devices) if visible_devices is not None else Alert.device_id.isnot(None)
    )
    visible_network = select(_network_devices.c.id).where(
        _network_devices.c.site_id.in_(list(ctx.allowed_site_ids))
    )
    return stmt.where(or_(device_clause, Alert.network_device_id.in_(visible_network)))


def _ensure_alert_in_scope(db: Session, ctx: SecurityContext, alert: Alert) -> None:
    if alert.device_id is not None:
        get_scoped_device(db, ctx, alert.device_id)
        return
    if ctx.allowed_site_ids is None:
        return
    site_id = db.execute(
        select(_network_devices.c.site_id).where(_network_devices.c.id == alert.network_device_id)
    ).scalar_one_or_none()
    if site_id not in ctx.allowed_site_ids:
        raise NotFoundError("Alerta no encontrada.", code="ALERT_NOT_FOUND")


def _alert_audit_metadata(alert: Alert) -> dict[str, Any]:
    if alert.device_id is not None:
        return {"device_id": str(alert.device_id), "metric_name": alert.metric_name}
    return {"network_device_id": str(alert.network_device_id), "metric_name": alert.metric_name}


@router.get("/alerts", response_model=PaginatedResponse[AlertOut])
def list_alerts(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    ctx: SecurityContext = Depends(require_permission("alerts:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AlertOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(Alert).where(Alert.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(Alert).where(Alert.tenant_id == tenant_id)
    stmt = _apply_alert_scope(stmt, ctx)
    count_stmt = _apply_alert_scope(count_stmt, ctx)

    if status_filter:
        stmt = stmt.where(Alert.status == status_filter)
        count_stmt = count_stmt.where(Alert.status == status_filter)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
        count_stmt = count_stmt.where(Alert.severity == severity)

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(desc(Alert.created_at)).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([AlertOut.model_validate(r) for r in rows], total, params)


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge_alert(
    alert_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("alerts:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AlertOut:
    tenant_id = ctx.require_tenant_id()
    alert = db.execute(
        select(Alert).where(Alert.id == alert_id, Alert.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Alerta no encontrada.", code="ALERT_NOT_FOUND")
    _ensure_alert_in_scope(db, ctx, alert)

    alert.status = "acknowledged"
    alert.acknowledged_by_user_id = ctx.user_id
    alert.acknowledged_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="alert.acknowledged",
        resource_type="alert",
        resource_id=alert.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata=_alert_audit_metadata(alert),
    )
    db.flush()
    db.refresh(alert)
    result = AlertOut.model_validate(alert)
    db.commit()
    return result


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
def resolve_alert(
    alert_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("alerts:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AlertOut:
    tenant_id = ctx.require_tenant_id()
    alert = db.execute(
        select(Alert).where(Alert.id == alert_id, Alert.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Alerta no encontrada.", code="ALERT_NOT_FOUND")
    _ensure_alert_in_scope(db, ctx, alert)

    alert.status = "resolved"
    alert.resolved_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="alert.resolved",
        resource_type="alert",
        resource_id=alert.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata=_alert_audit_metadata(alert),
    )
    db.flush()
    db.refresh(alert)
    result = AlertOut.model_validate(alert)
    db.commit()
    return result
