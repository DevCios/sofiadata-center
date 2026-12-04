from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.devices.scope import get_scoped_device
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.modules.software.models import DevicePatchState
from rmm_core.modules.software.schemas import AgentPatchReport, DevicePatchStateOut
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import DomainError, NotFoundError
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Software & Patches"])

# An agent clock may drift; never accept a scan time far in the future.
_MAX_SCAN_CLOCK_SKEW = timedelta(minutes=10)


@router.post("/agent/patches", response_model=DevicePatchStateOut)
async def ingest_agent_patches(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> DevicePatchStateOut:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        report = AgentPatchReport.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Informe de parches inválido.", code="INVALID_PATCH_REPORT") from exc

    scanned_at = _bounded_scan_time(report.scanned_at, now)
    state = db.execute(
        select(DevicePatchState).where(
            DevicePatchState.tenant_id == device.tenant_id,
            DevicePatchState.device_id == device.id,
        )
    ).scalar_one_or_none()
    if state is None:
        state = DevicePatchState(tenant_id=device.tenant_id, device_id=device.id)
        db.add(state)

    if report.scan_error:
        # A failed scan keeps the last good result and only records the error.
        state.last_error = report.scan_error
        state.last_error_at = scanned_at
    else:
        state.pending = [p.model_dump(mode="json") for p in report.pending]
        state.installed = [p.model_dump(mode="json") for p in report.installed]
        state.pending_count = len(report.pending)
        state.reboot_required = report.reboot_required or any(p.reboot_required for p in report.pending)
        state.scanned_at = scanned_at
        state.last_error = None
        state.last_error_at = None

    db.flush()
    db.refresh(state)
    result = DevicePatchStateOut.model_validate(state)
    db.commit()
    return result


@router.get("/devices/{device_id}/patches", response_model=DevicePatchStateOut)
def get_device_patches(
    device_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("monitoring:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DevicePatchStateOut:
    tenant_id = ctx.require_tenant_id()
    get_scoped_device(db, ctx, device_id)
    state = db.execute(
        select(DevicePatchState).where(
            DevicePatchState.tenant_id == tenant_id,
            DevicePatchState.device_id == device_id,
        )
    ).scalar_one_or_none()
    if state is None:
        raise NotFoundError("El equipo aún no ha reportado parches.", code="PATCH_STATE_NOT_FOUND")
    return DevicePatchStateOut.model_validate(state)


def _bounded_scan_time(reported: datetime | None, now: datetime) -> datetime:
    if reported is None or reported.tzinfo is None or reported > now + _MAX_SCAN_CLOCK_SKEW:
        return now
    return reported
