from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from datetime import time as dt_time

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy import Select, desc, func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation.models import AutomationJob, AutomationJobRun
from rmm_core.modules.automation.service import ensure_job_in_scope, scope_jobs
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.scope import (
    apply_device_scope,
    ensure_site_allowed,
    get_scoped_device,
    visible_device_ids,
)
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.modules.sites.models import Site
from rmm_core.modules.software.models import (
    DevicePatchState,
    MaintenanceWindow,
    PatchDeployment,
    SoftwareCatalogItem,
    SoftwareDeployment,
)
from rmm_core.modules.software.schemas import (
    PATCH_TARGET_STATES,
    TARGET_STATES,
    AgentPatchReport,
    CatalogItemCreate,
    CatalogItemOut,
    ComplianceDeviceOut,
    ComplianceReportOut,
    ComplianceSiteSummary,
    DeploymentCreate,
    DeploymentDetailOut,
    DeploymentOut,
    DeploymentTargetOut,
    DevicePatchStateOut,
    MaintenanceWindowCreate,
    MaintenanceWindowOut,
    PatchDeploymentCreate,
    PatchDeploymentDetailOut,
    PatchDeploymentOut,
    PatchTargetOut,
    PatchUpdateResultOut,
)
from rmm_core.modules.software.service import (
    COMPLIANCE_STATUSES,
    device_compliance,
    patch_target_state,
    target_state,
)
from rmm_core.shared import patching
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import ConflictError, DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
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


# =============================================================================
# S6.2 — WinGet catalog
# =============================================================================


@router.get("/software/catalog", response_model=PaginatedResponse[CatalogItemOut])
def list_catalog(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[CatalogItemOut]:
    tenant_id = ctx.require_tenant_id()
    where = SoftwareCatalogItem.tenant_id == tenant_id
    total = int(db.execute(select(func.count()).select_from(SoftwareCatalogItem).where(where)).scalar_one())
    rows = db.execute(
        select(SoftwareCatalogItem)
        .where(where)
        .order_by(SoftwareCatalogItem.display_name)
        .offset(params.offset)
        .limit(params.page_size)
    ).scalars()
    return build_paginated([CatalogItemOut.model_validate(r) for r in rows], total, params)


@router.post("/software/catalog", response_model=CatalogItemOut, status_code=status.HTTP_201_CREATED)
def create_catalog_item(
    payload: CatalogItemCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> CatalogItemOut:
    tenant_id = ctx.require_tenant_id()
    duplicate = db.execute(
        select(SoftwareCatalogItem.id).where(
            SoftwareCatalogItem.tenant_id == tenant_id,
            func.lower(SoftwareCatalogItem.package_id) == payload.package_id.lower(),
        )
    ).first()
    if duplicate is not None:
        raise ConflictError("El paquete ya está en el catálogo.", code="CATALOG_ITEM_EXISTS")

    item = SoftwareCatalogItem(
        tenant_id=tenant_id,
        package_id=payload.package_id,
        display_name=payload.display_name.strip(),
        pinned_version=payload.pinned_version,
        notes=payload.notes.strip(),
        created_by_user_id=ctx.user_id,
    )
    db.add(item)
    db.flush()
    record_audit(
        db,
        action="software.catalog_item_created",
        resource_type="software_catalog_item",
        resource_id=item.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"package_id": item.package_id, "pinned_version": item.pinned_version},
    )
    db.flush()
    db.refresh(item)
    result = CatalogItemOut.model_validate(item)
    db.commit()
    return result


@router.delete("/software/catalog/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_catalog_item(
    item_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    item = _get_catalog_item(db, tenant_id, item_id)
    used = db.execute(
        select(SoftwareDeployment.id).where(SoftwareDeployment.catalog_item_id == item.id).limit(1)
    ).first()
    if used is not None:
        raise ConflictError(
            "El paquete tiene despliegues registrados y no se puede eliminar.", code="CATALOG_ITEM_IN_USE"
        )
    record_audit(
        db,
        action="software.catalog_item_deleted",
        resource_type="software_catalog_item",
        resource_id=item.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"package_id": item.package_id},
    )
    db.delete(item)
    db.commit()


def _get_catalog_item(db: Session, tenant_id: uuid.UUID, item_id: uuid.UUID) -> SoftwareCatalogItem:
    item = db.execute(
        select(SoftwareCatalogItem).where(
            SoftwareCatalogItem.id == item_id, SoftwareCatalogItem.tenant_id == tenant_id
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Paquete no encontrado en el catálogo.", code="CATALOG_ITEM_NOT_FOUND")
    return item


# =============================================================================
# S6.2 — Deployments (typed automation jobs, always two-person approved)
# =============================================================================

# WinGet installers can be slow; the agent enforces the same bound.
SOFTWARE_JOB_TIMEOUT_SECONDS = 1800


def _windows_targets(
    db: Session, ctx: SecurityContext, tenant_id: uuid.UUID, device_ids: list[uuid.UUID]
) -> list[Device]:
    """Active Windows devices the user may reach; any other id rejects the request."""
    unique_device_ids = list(dict.fromkeys(device_ids))
    devices = list(
        db.execute(
            apply_device_scope(
                select(Device).where(
                    Device.tenant_id == tenant_id,
                    Device.id.in_(unique_device_ids),
                    Device.revoked_at.is_(None),
                    Device.status != "revoked",
                ),
                ctx,
                Device.id,
            )
        ).scalars()
    )
    if len(devices) != len(unique_device_ids):
        raise DomainError(
            "Uno o más dispositivos objetivo no existen, pertenecen a otro tenant o están revocados.",
            code="INVALID_TARGET_DEVICES",
        )
    not_windows = [d.hostname for d in devices if d.os_family != "windows"]
    if not_windows:
        raise DomainError(
            f"Esta acción solo está disponible en Windows: {', '.join(sorted(not_windows))}.",
            code="UNSUPPORTED_TARGET_OS",
        )
    return devices


@router.post("/software/deployments", response_model=DeploymentOut, status_code=status.HTTP_201_CREATED)
def create_deployment(
    payload: DeploymentCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeploymentOut:
    tenant_id = ctx.require_tenant_id()
    item = _get_catalog_item(db, tenant_id, payload.catalog_item_id)

    devices = _windows_targets(db, ctx, tenant_id, payload.device_ids)

    version = None if payload.operation == "uninstall" else item.pinned_version
    scheduled_for = payload.scheduled_for
    if scheduled_for is not None and scheduled_for.tzinfo is None:
        scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)

    # Every software deployment needs a second person (stage-6 plan, criterion 3).
    job = AutomationJob(
        tenant_id=tenant_id,
        kind="software",
        script_id=None,
        action={"operation": payload.operation, "package_id": item.package_id, "version": version},
        name=f"{payload.operation} {item.display_name}"[:160],
        parameters={},
        status="awaiting_approval",
        requires_approval=True,
        max_concurrency=payload.max_concurrency,
        timeout_seconds=SOFTWARE_JOB_TIMEOUT_SECONDS,
        scheduled_for=scheduled_for,
        created_by_user_id=ctx.user_id,
    )
    db.add(job)
    db.flush()
    for dev in devices:
        db.add(AutomationJobRun(tenant_id=tenant_id, job_id=job.id, device_id=dev.id, status="pending"))

    deployment = SoftwareDeployment(
        tenant_id=tenant_id,
        catalog_item_id=item.id,
        job_id=job.id,
        operation=payload.operation,
        package_id=item.package_id,
        version=version,
        created_by_user_id=ctx.user_id,
    )
    db.add(deployment)
    db.flush()
    record_audit(
        db,
        action="software.deployment_created",
        resource_type="software_deployment",
        resource_id=deployment.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={
            "job_id": str(job.id),
            "operation": payload.operation,
            "package_id": item.package_id,
            "version": version,
            "target_count": len(devices),
        },
    )
    db.flush()
    result = _deployment_out(deployment, item, job, _runs_by_job(db, [job.id]).get(job.id, []))
    db.commit()
    return result


@router.get("/software/deployments", response_model=PaginatedResponse[DeploymentOut])
def list_deployments(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[DeploymentOut]:
    tenant_id = ctx.require_tenant_id()
    base = (
        select(SoftwareDeployment, SoftwareCatalogItem, AutomationJob)
        .join(SoftwareCatalogItem, SoftwareCatalogItem.id == SoftwareDeployment.catalog_item_id)
        .join(AutomationJob, AutomationJob.id == SoftwareDeployment.job_id)
        .where(SoftwareDeployment.tenant_id == tenant_id)
    )
    visible_jobs = scope_jobs(select(AutomationJob.id).where(AutomationJob.tenant_id == tenant_id), ctx)
    base = base.where(SoftwareDeployment.job_id.in_(visible_jobs))
    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())
    rows = db.execute(
        base.order_by(desc(SoftwareDeployment.created_at)).offset(params.offset).limit(params.page_size)
    ).all()
    runs = _runs_by_job(db, [job.id for _, _, job in rows])
    items = [_deployment_out(dep, item, job, runs.get(job.id, [])) for dep, item, job in rows]
    return build_paginated(items, total, params)


@router.get("/software/deployments/{deployment_id}", response_model=DeploymentDetailOut)
def get_deployment(
    deployment_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DeploymentDetailOut:
    tenant_id = ctx.require_tenant_id()
    row = db.execute(
        select(SoftwareDeployment, SoftwareCatalogItem, AutomationJob)
        .join(SoftwareCatalogItem, SoftwareCatalogItem.id == SoftwareDeployment.catalog_item_id)
        .join(AutomationJob, AutomationJob.id == SoftwareDeployment.job_id)
        .where(SoftwareDeployment.id == deployment_id, SoftwareDeployment.tenant_id == tenant_id)
    ).first()
    if row is None:
        raise NotFoundError("Despliegue no encontrado.", code="DEPLOYMENT_NOT_FOUND")
    deployment, item, job = row
    try:
        ensure_job_in_scope(db, ctx, job.id)
    except NotFoundError as exc:
        raise NotFoundError("Despliegue no encontrado.", code="DEPLOYMENT_NOT_FOUND") from exc

    runs = _runs_by_job(db, [job.id]).get(job.id, [])
    hostnames = dict(
        db.execute(
            select(Device.id, Device.hostname).where(
                Device.tenant_id == tenant_id, Device.id.in_([r.device_id for r in runs])
            )
        ).all()
    )
    targets = []
    for run in runs:
        st = target_state(run, deployment.operation, deployment.version)
        targets.append(
            DeploymentTargetOut(
                run_id=run.id,
                device_id=run.device_id,
                hostname=hostnames.get(run.device_id, ""),
                state=st.state,
                run_status=run.status,
                detail=st.detail,
                installed_version=st.installed_version,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
        )
    summary = _deployment_out(deployment, item, job, runs)
    return DeploymentDetailOut(**summary.model_dump(), targets=targets)


def _runs_by_job(db: Session, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AutomationJobRun]]:
    grouped: dict[uuid.UUID, list[AutomationJobRun]] = defaultdict(list)
    if not job_ids:
        return grouped
    for run in db.execute(
        select(AutomationJobRun).where(AutomationJobRun.job_id.in_(job_ids)).order_by(AutomationJobRun.created_at)
    ).scalars():
        grouped[run.job_id].append(run)
    return grouped


def _deployment_out(
    deployment: SoftwareDeployment,
    item: SoftwareCatalogItem,
    job: AutomationJob,
    runs: list[AutomationJobRun],
) -> DeploymentOut:
    counts = {state: 0 for state in TARGET_STATES}
    for run in runs:
        counts[target_state(run, deployment.operation, deployment.version).state] += 1
    return DeploymentOut(
        id=deployment.id,
        tenant_id=deployment.tenant_id,
        catalog_item_id=deployment.catalog_item_id,
        job_id=job.id,
        display_name=item.display_name,
        operation=deployment.operation,
        package_id=deployment.package_id,
        version=deployment.version,
        job_status=job.status,
        created_by_user_id=deployment.created_by_user_id,
        approved_by_user_id=job.approved_by_user_id,
        created_at=deployment.created_at,
        counts=counts,
    )


# =============================================================================
# S6.3 — Maintenance windows
# =============================================================================


def _window_out(window: MaintenanceWindow, now: datetime) -> MaintenanceWindowOut:
    out = MaintenanceWindowOut.model_validate(window)
    out.is_open_now = patching.open_window_end(_snapshot(window), now) is not None
    return out


def _snapshot(window: MaintenanceWindow) -> dict[str, object]:
    return patching.window_snapshot(
        window.timezone, list(window.days_of_week), window.start_time, window.duration_minutes
    )


@router.get("/software/maintenance-windows", response_model=list[MaintenanceWindowOut])
def list_maintenance_windows(
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[MaintenanceWindowOut]:
    tenant_id = ctx.require_tenant_id()
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(MaintenanceWindow).where(MaintenanceWindow.tenant_id == tenant_id).order_by(MaintenanceWindow.name)
    ).scalars()
    return [_window_out(w, now) for w in rows]


@router.post(
    "/software/maintenance-windows", response_model=MaintenanceWindowOut, status_code=status.HTTP_201_CREATED
)
def create_maintenance_window(
    payload: MaintenanceWindowCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> MaintenanceWindowOut:
    tenant_id = ctx.require_tenant_id()
    name = payload.name.strip()
    exists = db.execute(
        select(MaintenanceWindow.id).where(MaintenanceWindow.tenant_id == tenant_id, MaintenanceWindow.name == name)
    ).first()
    if exists is not None:
        raise ConflictError("Ya existe una ventana con ese nombre.", code="MAINTENANCE_WINDOW_EXISTS")
    hour, minute = (int(x) for x in payload.start_time.split(":"))
    window = MaintenanceWindow(
        tenant_id=tenant_id,
        name=name,
        timezone=payload.timezone,
        days_of_week=payload.days_of_week,
        start_time=dt_time(hour, minute),
        duration_minutes=payload.duration_minutes,
        created_by_user_id=ctx.user_id,
    )
    db.add(window)
    db.flush()
    record_audit(
        db,
        action="software.maintenance_window_created",
        resource_type="maintenance_window",
        resource_id=window.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata=_snapshot(window),
    )
    db.flush()
    db.refresh(window)
    result = _window_out(window, datetime.now(timezone.utc))
    db.commit()
    return result


@router.delete("/software/maintenance-windows/{window_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_maintenance_window(
    window_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    window = _get_window(db, tenant_id, window_id)
    used = db.execute(
        select(PatchDeployment.id).where(PatchDeployment.maintenance_window_id == window.id).limit(1)
    ).first()
    if used is not None:
        raise ConflictError(
            "La ventana tiene despliegues de parches y no se puede eliminar.", code="MAINTENANCE_WINDOW_IN_USE"
        )
    record_audit(
        db,
        action="software.maintenance_window_deleted",
        resource_type="maintenance_window",
        resource_id=window.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": window.name},
    )
    db.delete(window)
    db.commit()


def _get_window(db: Session, tenant_id: uuid.UUID, window_id: uuid.UUID) -> MaintenanceWindow:
    window = db.execute(
        select(MaintenanceWindow).where(MaintenanceWindow.id == window_id, MaintenanceWindow.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if window is None:
        raise NotFoundError("Ventana de mantenimiento no encontrada.", code="MAINTENANCE_WINDOW_NOT_FOUND")
    return window


# =============================================================================
# S6.3 — Windows Update deployments (typed `patch` jobs, two-person approved)
# =============================================================================

# Downloading and installing updates can take long; the agent enforces the same bound.
PATCH_JOB_TIMEOUT_SECONDS = 7200


@router.post("/software/patch-deployments", response_model=PatchDeploymentOut, status_code=status.HTTP_201_CREATED)
def create_patch_deployment(
    payload: PatchDeploymentCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PatchDeploymentOut:
    tenant_id = ctx.require_tenant_id()

    if payload.site_id is not None:
        ensure_site_allowed(ctx, payload.site_id)
        site = db.execute(
            select(Site.id).where(Site.id == payload.site_id, Site.tenant_id == tenant_id)
        ).scalar_one_or_none()
        if site is None:
            raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
        device_ids = list(
            db.execute(
                select(Device.id).where(
                    Device.tenant_id == tenant_id,
                    Device.site_id == payload.site_id,
                    Device.os_family == "windows",
                    Device.revoked_at.is_(None),
                    Device.status != "revoked",
                )
            ).scalars()
        )
        if not device_ids:
            raise DomainError("La sucursal no tiene equipos Windows activos.", code="NO_TARGET_DEVICES")
    else:
        device_ids = payload.device_ids
    devices = _windows_targets(db, ctx, tenant_id, device_ids)

    window: MaintenanceWindow | None = None
    if payload.maintenance_window_id is not None:
        window = _get_window(db, tenant_id, payload.maintenance_window_id)

    job = AutomationJob(
        tenant_id=tenant_id,
        kind="patch",
        script_id=None,
        action={
            "kbs": payload.kbs,
            "classifications": payload.classifications,
            "reboot_policy": payload.reboot_policy,
            "window": _snapshot(window) if window else None,
        },
        name=payload.name.strip(),
        parameters={},
        status="awaiting_approval",
        requires_approval=True,
        max_concurrency=payload.max_concurrency,
        timeout_seconds=PATCH_JOB_TIMEOUT_SECONDS,
        created_by_user_id=ctx.user_id,
    )
    db.add(job)
    db.flush()
    for dev in devices:
        db.add(AutomationJobRun(tenant_id=tenant_id, job_id=job.id, device_id=dev.id, status="pending"))

    deployment = PatchDeployment(
        tenant_id=tenant_id,
        job_id=job.id,
        name=job.name,
        kbs=payload.kbs,
        classifications=payload.classifications,
        reboot_policy=payload.reboot_policy,
        maintenance_window_id=window.id if window else None,
        site_id=payload.site_id,
        created_by_user_id=ctx.user_id,
    )
    db.add(deployment)
    db.flush()
    record_audit(
        db,
        action="software.patch_deployment_created",
        resource_type="patch_deployment",
        resource_id=deployment.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={
            "job_id": str(job.id),
            "kbs": payload.kbs,
            "classifications": payload.classifications,
            "reboot_policy": payload.reboot_policy,
            "maintenance_window_id": str(window.id) if window else None,
            "site_id": str(payload.site_id) if payload.site_id else None,
            "target_count": len(devices),
        },
    )
    db.flush()
    result = _patch_deployment_out(deployment, job, window, _runs_by_job(db, [job.id]).get(job.id, []))
    db.commit()
    return result


def _patch_rows(
    db: Session, ctx: SecurityContext, tenant_id: uuid.UUID
) -> Select[PatchDeployment, AutomationJob, MaintenanceWindow]:
    visible_jobs = scope_jobs(select(AutomationJob.id).where(AutomationJob.tenant_id == tenant_id), ctx)
    return (
        select(PatchDeployment, AutomationJob, MaintenanceWindow)
        .join(AutomationJob, AutomationJob.id == PatchDeployment.job_id)
        .outerjoin(MaintenanceWindow, MaintenanceWindow.id == PatchDeployment.maintenance_window_id)
        .where(PatchDeployment.tenant_id == tenant_id, PatchDeployment.job_id.in_(visible_jobs))
    )


@router.get("/software/patch-deployments", response_model=PaginatedResponse[PatchDeploymentOut])
def list_patch_deployments(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[PatchDeploymentOut]:
    tenant_id = ctx.require_tenant_id()
    base = _patch_rows(db, ctx, tenant_id)
    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())
    rows = db.execute(
        base.order_by(desc(PatchDeployment.created_at)).offset(params.offset).limit(params.page_size)
    ).all()
    runs = _runs_by_job(db, [job.id for _, job, _ in rows])
    items = [_patch_deployment_out(dep, job, window, runs.get(job.id, [])) for dep, job, window in rows]
    return build_paginated(items, total, params)


@router.get("/software/patch-deployments/{deployment_id}", response_model=PatchDeploymentDetailOut)
def get_patch_deployment(
    deployment_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PatchDeploymentDetailOut:
    tenant_id = ctx.require_tenant_id()
    row = db.execute(_patch_rows(db, ctx, tenant_id).where(PatchDeployment.id == deployment_id)).first()
    if row is None:
        raise NotFoundError("Despliegue de parches no encontrado.", code="PATCH_DEPLOYMENT_NOT_FOUND")
    deployment, job, window = row
    runs = _runs_by_job(db, [job.id]).get(job.id, [])
    device_ids = [r.device_id for r in runs]
    hostnames = dict(
        db.execute(select(Device.id, Device.hostname).where(Device.tenant_id == tenant_id, Device.id.in_(device_ids))).all()
    )
    # Current pending count from the latest scan (the agent rescans after installing).
    pending = dict(
        db.execute(
            select(DevicePatchState.device_id, DevicePatchState.pending_count).where(
                DevicePatchState.tenant_id == tenant_id, DevicePatchState.device_id.in_(device_ids)
            )
        ).all()
    )
    targets = []
    for run in runs:
        st = patch_target_state(run)
        targets.append(
            PatchTargetOut(
                run_id=run.id,
                device_id=run.device_id,
                hostname=hostnames.get(run.device_id, ""),
                state=st.state,
                run_status=run.status,
                detail=st.detail,
                reboot_status=st.reboot_status,
                updates=[PatchUpdateResultOut(**u) for u in st.updates],
                pending_count=pending.get(run.device_id),
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
        )
    summary = _patch_deployment_out(deployment, job, window, runs)
    return PatchDeploymentDetailOut(**summary.model_dump(), targets=targets)


def _patch_deployment_out(
    deployment: PatchDeployment,
    job: AutomationJob,
    window: MaintenanceWindow | None,
    runs: list[AutomationJobRun],
) -> PatchDeploymentOut:
    counts = {state: 0 for state in PATCH_TARGET_STATES}
    for run in runs:
        counts[patch_target_state(run).state] += 1
    return PatchDeploymentOut(
        id=deployment.id,
        tenant_id=deployment.tenant_id,
        job_id=job.id,
        name=deployment.name,
        kbs=list(deployment.kbs),
        classifications=list(deployment.classifications),
        reboot_policy=deployment.reboot_policy,
        maintenance_window_id=deployment.maintenance_window_id,
        maintenance_window_name=window.name if window else None,
        site_id=deployment.site_id,
        job_status=job.status,
        created_by_user_id=deployment.created_by_user_id,
        approved_by_user_id=job.approved_by_user_id,
        created_at=deployment.created_at,
        counts=counts,
    )


# --- S6.4: patch compliance -------------------------------------------------


@router.get("/software/compliance", response_model=ComplianceReportOut)
def get_patch_compliance(
    site_id: uuid.UUID | None = None,
    ctx: SecurityContext = Depends(require_permission("monitoring:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ComplianceReportOut:
    """Windows Update compliance of every active Windows device the user can see."""
    tenant_id = ctx.require_tenant_id()
    if site_id is not None:
        ensure_site_allowed(ctx, site_id)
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
    visible = visible_device_ids(ctx)
    if visible is not None:
        stmt = stmt.where(Device.id.in_(visible))
    rows = db.execute(stmt).all()

    now = datetime.now(timezone.utc)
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
