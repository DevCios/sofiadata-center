"""Windows Update compliance report, shared by the API and the reports module (S6.4, S7.3)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.devices.models import Device
from rmm_core.modules.sites.models import Site
from rmm_core.modules.software.models import DevicePatchState
from rmm_core.modules.software.schemas import (
    ComplianceDeviceOut,
    ComplianceReportOut,
    ComplianceSiteSummary,
)
from rmm_core.modules.software.service import COMPLIANCE_STATUSES, device_compliance


def compliance_report(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    allowed_site_ids: tuple[uuid.UUID, ...] | None,
    site_id: uuid.UUID | None,
    now: datetime,
) -> ComplianceReportOut:
    """Compliance of every active Windows device in scope (the caller checks site access)."""
    stmt = (
        select(Device, DevicePatchState, Site.name)
        .outerjoin(
            DevicePatchState,
            (DevicePatchState.device_id == Device.id) & (DevicePatchState.tenant_id == Device.tenant_id),
        )
        .outerjoin(Site, Site.id == Device.site_id)
        .where(
            Device.tenant_id == tenant_id,
            Device.os_family == "windows",
            Device.revoked_at.is_(None),
            Device.status != "revoked",
        )
        .order_by(Device.hostname)
    )
    if site_id is not None:
        stmt = stmt.where(Device.site_id == site_id)
    if allowed_site_ids is not None:
        stmt = stmt.where(Device.site_id.in_(list(allowed_site_ids)))
    rows = db.execute(stmt).all()

    devices: list[ComplianceDeviceOut] = []
    sites: dict[uuid.UUID | None, ComplianceSiteSummary] = {}
    totals = dict.fromkeys(COMPLIANCE_STATUSES, 0)
    for device, state, site_name in rows:
        verdict = device_compliance(state, now)
        totals[verdict.status] += 1
        summary = sites.setdefault(
            device.site_id,
            ComplianceSiteSummary(
                site_id=device.site_id,
                site_name=site_name,
                total=0,
                counts=dict.fromkeys(COMPLIANCE_STATUSES, 0),
            ),
        )
        summary.total += 1
        summary.counts[verdict.status] += 1
        devices.append(
            ComplianceDeviceOut(
                device_id=device.id,
                hostname=device.hostname,
                site_id=device.site_id,
                site_name=site_name,
                status=verdict.status,
                pending_count=state.pending_count if state else 0,
                blocking_count=verdict.blocking_count,
                reboot_required=bool(state and state.reboot_required),
                scanned_at=state.scanned_at if state else None,
                last_error=state.last_error if state else None,
                reasons=list(verdict.reasons),
            )
        )
    total = len(devices)
    return ComplianceReportOut(
        generated_at=now,
        total=total,
        compliance_percent=round(100 * totals["compliant"] / total, 1) if total else None,
        counts=totals,
        sites=sorted(sites.values(), key=lambda s: (s.site_name or "").lower()),
        devices=devices,
    )
