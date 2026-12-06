"""Asset lifecycle API (Stage 7 S7.4, ADR-0011)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rmm_core.modules.assets.models import Asset, AssetEvent
from rmm_core.modules.assets.schemas import (
    AssetCreate,
    AssetDetailOut,
    AssetEventOut,
    AssetFields,
    AssetOut,
    AssetStatusChange,
    AssetSummaryOut,
    AssetUpdate,
    LinkCandidateOut,
)
from rmm_core.modules.assets.service import (
    WARRANTY_NOTICE_DAYS,
    add_event,
    change_status,
    days_left,
    refresh_warranty,
    today_utc,
)
from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.departments.models import Department
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.scope import ensure_site_allowed, get_scoped_device
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.network.models import NetworkDevice
from rmm_core.modules.sites.models import Site
from rmm_core.modules.users.models import User
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Assets"])

AnySelect = Select
StmtT = TypeVar("StmtT", bound=AnySelect)

# Fields compared to describe an update in the asset history.
_TRACKED = (
    "asset_tag", "name", "category", "manufacturer", "model", "serial_number", "site_id", "department_id",
    "device_id", "network_device_id", "supplier", "purchase_date", "purchase_cost", "warranty_expires_on", "notes",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _scope(stmt: StmtT, ctx: SecurityContext) -> StmtT:
    """Site-restricted users only see assets of their sites (never those without one)."""
    if ctx.allowed_site_ids is None:
        return stmt
    return stmt.where(Asset.site_id.in_(list(ctx.allowed_site_ids)))


def _get_asset(db: Session, ctx: SecurityContext, asset_id: uuid.UUID, *, for_update: bool = False) -> Asset:
    stmt = _scope(select(Asset).where(Asset.id == asset_id, Asset.tenant_id == ctx.require_tenant_id()), ctx)
    if for_update:
        stmt = stmt.with_for_update()
    asset = db.execute(stmt).scalar_one_or_none()
    if asset is None:
        raise NotFoundError("Activo no encontrado.", code="ASSET_NOT_FOUND")
    return asset


def _rows(ctx: SecurityContext) -> AnySelect:
    return _scope(
        select(Asset, Site.name, Department.name, Device.hostname, NetworkDevice.name)
        .outerjoin(Site, Site.id == Asset.site_id)
        .outerjoin(Department, Department.id == Asset.department_id)
        .outerjoin(Device, Device.id == Asset.device_id)
        .outerjoin(NetworkDevice, NetworkDevice.id == Asset.network_device_id)
        .where(Asset.tenant_id == ctx.require_tenant_id()),
        ctx,
    )


def _out(row: Any, today: date) -> AssetOut:
    asset, site_name, department_name, hostname, nd_name = row
    return AssetOut(
        id=asset.id,
        asset_tag=asset.asset_tag,
        name=asset.name,
        category=asset.category,
        manufacturer=asset.manufacturer,
        model=asset.model,
        serial_number=asset.serial_number,
        status=asset.status,
        site_id=asset.site_id,
        site_name=site_name,
        department_id=asset.department_id,
        department_name=department_name,
        device_id=asset.device_id,
        device_hostname=hostname,
        network_device_id=asset.network_device_id,
        network_device_name=nd_name,
        assignee_name=asset.assignee_name,
        assignee_email=asset.assignee_email,
        supplier=asset.supplier,
        purchase_date=asset.purchase_date,
        purchase_cost=asset.purchase_cost,
        warranty_expires_on=asset.warranty_expires_on,
        warranty_state=asset.warranty_state,
        warranty_days_left=days_left(asset.warranty_expires_on, today) if asset.status != "retired" else None,
        notes=asset.notes,
        retired_at=asset.retired_at,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


def _detail(db: Session, ctx: SecurityContext, asset_id: uuid.UUID) -> AssetDetailOut:
    row = db.execute(_rows(ctx).where(Asset.id == asset_id)).one_or_none()
    if row is None:
        raise NotFoundError("Activo no encontrado.", code="ASSET_NOT_FOUND")
    events = db.execute(
        select(AssetEvent, User.full_name)
        .outerjoin(User, User.id == AssetEvent.author_user_id)
        .where(AssetEvent.asset_id == asset_id)
        .order_by(AssetEvent.created_at.desc(), AssetEvent.id.desc())
    ).all()
    base = _out(row, today_utc())
    return AssetDetailOut(
        **base.model_dump(),
        events=[
            AssetEventOut(id=e.id, kind=e.kind, author_name=name, data=e.data, created_at=e.created_at)
            for e, name in events
        ],
    )


def _commit_detail(db: Session, ctx: SecurityContext, asset_id: uuid.UUID) -> AssetDetailOut:
    """Read the result inside the transaction (RLS context is transaction-local), then commit."""
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _conflict(exc) from exc
    out = _detail(db, ctx, asset_id)
    db.commit()
    return out


def _conflict(exc: IntegrityError) -> DomainError:
    text = str(exc.orig).lower()
    if "tag" in text:
        return DomainError("Ya existe un activo con esa etiqueta.", code="ASSET_TAG_EXISTS")
    if "device" in text:
        return DomainError("Ese equipo ya está enlazado con otro activo.", code="ASSET_LINK_EXISTS")
    return DomainError("El activo entra en conflicto con otro registro.", code="ASSET_CONFLICT")


def _resolve_links(db: Session, ctx: SecurityContext, payload: AssetFields) -> uuid.UUID | None:
    """Validate site, department and linked equipment; return the effective site."""
    tenant_id = ctx.require_tenant_id()
    site_id = payload.site_id
    if payload.device_id is not None:
        device = get_scoped_device(db, ctx, payload.device_id)
        site_id = site_id or device.site_id
    if payload.network_device_id is not None:
        nd = db.execute(
            select(NetworkDevice).where(
                NetworkDevice.id == payload.network_device_id, NetworkDevice.tenant_id == tenant_id
            )
        ).scalar_one_or_none()
        if nd is None:
            raise NotFoundError("Dispositivo de red no encontrado.", code="NETWORK_DEVICE_NOT_FOUND")
        site_id = site_id or nd.site_id
    if payload.department_id is not None:
        dept = db.execute(
            select(Department).where(
                Department.id == payload.department_id,
                Department.tenant_id == tenant_id,
                Department.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Departamento no encontrado.", code="DEPARTMENT_NOT_FOUND")
        if site_id is not None and dept.site_id != site_id:
            raise DomainError("El departamento no pertenece a esa sucursal.", code="ASSET_DEPARTMENT_SITE_MISMATCH")
        site_id = dept.site_id
    if site_id is not None:
        exists = db.execute(
            select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
        ).first()
        if exists is None:
            raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
    if ctx.allowed_site_ids is not None:
        ensure_site_allowed(ctx, site_id)
    return site_id


def _apply_fields(asset: Asset, payload: AssetFields, site_id: uuid.UUID | None) -> None:
    for field in _TRACKED:
        setattr(asset, field, getattr(payload, field))
    asset.site_id = site_id


def _warranty_filter(stmt: StmtT, warranty: str, today: date) -> StmtT:
    """Filter by date, so the list is right even before the hourly sweep runs."""
    live = stmt.where(Asset.status != "retired", Asset.warranty_expires_on.is_not(None))
    if warranty == "expired":
        return live.where(Asset.warranty_expires_on < today)
    return live.where(
        Asset.warranty_expires_on >= today,
        Asset.warranty_expires_on <= today + timedelta(days=WARRANTY_NOTICE_DAYS),
    )


@router.get("/assets", response_model=PaginatedResponse[AssetOut])
def list_assets(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(in_stock|assigned|in_repair|retired)$"),
    category: str | None = Query(default=None, max_length=24),
    site_id: uuid.UUID | None = None,
    warranty: str | None = Query(default=None, pattern="^(expiring|expired)$"),
    q: str | None = Query(default=None, max_length=100),
    ctx: SecurityContext = Depends(require_permission("assets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AssetOut]:
    today = today_utc()
    stmt = _rows(ctx)
    if status_filter:
        stmt = stmt.where(Asset.status == status_filter)
    if category:
        stmt = stmt.where(Asset.category == category)
    if site_id:
        stmt = stmt.where(Asset.site_id == site_id)
    if warranty:
        stmt = _warranty_filter(stmt, warranty, today)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Asset.asset_tag).like(like),
                func.lower(Asset.name).like(like),
                func.lower(Asset.serial_number).like(like),
                func.lower(Asset.assignee_name).like(like),
            )
        )
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Asset.asset_tag).offset(params.offset).limit(params.page_size)).all()
    return build_paginated([_out(r, today) for r in rows], total, params)


@router.get("/assets/summary", response_model=AssetSummaryOut)
def summary(
    ctx: SecurityContext = Depends(require_permission("assets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AssetSummaryOut:
    today = today_utc()
    base = _scope(select(Asset).where(Asset.tenant_id == ctx.require_tenant_id()), ctx)
    scoped = base.subquery()
    by_status: dict[str, int] = {
        s: n for s, n in db.execute(select(scoped.c.status, func.count()).group_by(scoped.c.status)).all()
    }
    # Same shape again, filtered in SQL: counts the warranty notices by date.
    counts = {
        w: db.execute(select(func.count()).select_from(_warranty_filter(base, w, today).subquery())).scalar_one()
        for w in ("expiring", "expired")
    }
    return AssetSummaryOut(
        total=sum(by_status.values()),
        by_status={s: int(by_status.get(s, 0)) for s in ("in_stock", "assigned", "in_repair", "retired")},
        warranty_expiring=counts["expiring"],
        warranty_expired=counts["expired"],
        warranty_notice_days=WARRANTY_NOTICE_DAYS,
    )


@router.get("/assets/link-candidates", response_model=list[LinkCandidateOut])
def link_candidates(
    ctx: SecurityContext = Depends(require_permission("assets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[LinkCandidateOut]:
    """Enrolled and network devices of the user's scope that no asset links yet."""
    tenant_id = ctx.require_tenant_id()
    linked_devices = select(Asset.device_id).where(Asset.tenant_id == tenant_id, Asset.device_id.is_not(None))
    linked_nds = select(Asset.network_device_id).where(
        Asset.tenant_id == tenant_id, Asset.network_device_id.is_not(None)
    )
    devices = select(Device.id, Device.hostname, Device.site_id, Site.name).outerjoin(
        Site, Site.id == Device.site_id
    ).where(Device.tenant_id == tenant_id, Device.id.not_in(linked_devices))
    nds = select(NetworkDevice.id, NetworkDevice.name, NetworkDevice.site_id, Site.name).join(
        Site, Site.id == NetworkDevice.site_id
    ).where(NetworkDevice.tenant_id == tenant_id, NetworkDevice.id.not_in(linked_nds))
    if ctx.allowed_site_ids is not None:
        allowed = list(ctx.allowed_site_ids)
        devices = devices.where(Device.site_id.in_(allowed))
        nds = nds.where(NetworkDevice.site_id.in_(allowed))
    out = [
        LinkCandidateOut(kind="device", id=i, name=n, site_id=s, site_name=sn)
        for i, n, s, sn in db.execute(devices.order_by(Device.hostname)).all()
    ]
    out += [
        LinkCandidateOut(kind="network_device", id=i, name=n, site_id=s, site_name=sn)
        for i, n, s, sn in db.execute(nds.order_by(NetworkDevice.name)).all()
    ]
    return out


@router.get("/assets/{asset_id}", response_model=AssetDetailOut)
def get_asset(
    asset_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("assets:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AssetDetailOut:
    return _detail(db, ctx, asset_id)


@router.post("/assets", response_model=AssetDetailOut, status_code=status.HTTP_201_CREATED)
def create_asset(
    payload: AssetCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("assets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AssetDetailOut:
    tenant_id = ctx.require_tenant_id()
    site_id = _resolve_links(db, ctx, payload)
    asset = Asset(
        tenant_id=tenant_id,
        status=payload.status,
        assignee_name=payload.assignee_name if payload.status == "assigned" else "",
        assignee_email=str(payload.assignee_email) if payload.status == "assigned" else "",
        warranty_state="none",
        created_by_user_id=ctx.user_id,
    )
    _apply_fields(asset, payload, site_id)
    db.add(asset)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _conflict(exc) from exc
    add_event(db, asset, "created", ctx.user_id, {"status": asset.status, "assignee": asset.assignee_name})
    refresh_warranty(db, asset, today_utc())
    record_audit(
        db, action="asset.created", resource_type="asset", resource_id=asset.id, tenant_id=tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"asset_tag": asset.asset_tag, "status": asset.status},
    )
    return _commit_detail(db, ctx, asset.id)


@router.put("/assets/{asset_id}", response_model=AssetDetailOut)
def update_asset(
    asset_id: uuid.UUID,
    payload: AssetUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("assets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AssetDetailOut:
    asset = _get_asset(db, ctx, asset_id, for_update=True)
    site_id = _resolve_links(db, ctx, payload)
    before = {f: getattr(asset, f) for f in _TRACKED}
    _apply_fields(asset, payload, site_id)
    changed = sorted(f for f in _TRACKED if getattr(asset, f) != before[f])
    if changed:
        add_event(db, asset, "updated", ctx.user_id, {"fields": changed})
        refresh_warranty(db, asset, today_utc())
        record_audit(
            db, action="asset.updated", resource_type="asset", resource_id=asset.id, tenant_id=asset.tenant_id,
            actor_id=ctx.user_id, ip_address=client_ip(request), metadata={"fields": changed},
        )
    return _commit_detail(db, ctx, asset.id)


@router.post("/assets/{asset_id}/status", response_model=AssetDetailOut)
def set_status(
    asset_id: uuid.UUID,
    payload: AssetStatusChange,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("assets:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> AssetDetailOut:
    asset = _get_asset(db, ctx, asset_id, for_update=True)
    old = asset.status
    change_status(
        db,
        asset,
        new_status=payload.status,
        assignee_name=payload.assignee_name,
        assignee_email=str(payload.assignee_email),
        note=payload.note,
        author_user_id=ctx.user_id,
        now=_now(),
    )
    record_audit(
        db, action="asset.status_changed", resource_type="asset", resource_id=asset.id, tenant_id=asset.tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request),
        metadata={"from": old, "to": asset.status, "assignee": asset.assignee_name},
    )
    return _commit_detail(db, ctx, asset.id)


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(
    asset_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("assets:manage", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    asset = _get_asset(db, ctx, asset_id, for_update=True)
    record_audit(
        db, action="asset.deleted", resource_type="asset", resource_id=asset.id, tenant_id=asset.tenant_id,
        actor_id=ctx.user_id, ip_address=client_ip(request), metadata={"asset_tag": asset.asset_tag},
    )
    # Portable cascade (SQLite in unit tests does not enforce the composite FK).
    db.query(AssetEvent).filter(AssetEvent.asset_id == asset.id).delete(synchronize_session=False)
    db.delete(asset)
    db.commit()
