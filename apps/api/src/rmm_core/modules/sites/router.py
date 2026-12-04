from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.departments.models import Department
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.sites.models import Site
from rmm_core.modules.sites.schemas import SiteCreate, SiteOut, SiteUpdate
from rmm_core.shared.db import get_db, utcnow
from rmm_core.shared.errors import ConflictError, NotFoundError
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(prefix="/sites", tags=["Sites"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.get("", response_model=PaginatedResponse[SiteOut])
def list_sites(
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=100),
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: SecurityContext = Depends(require_permission("sites:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[SiteOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(Site).where(Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    count_stmt = (
        select(func.count())
        .select_from(Site)
        .where(Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    )
    if ctx.allowed_site_ids is not None:
        stmt = stmt.where(Site.id.in_(ctx.allowed_site_ids))
        count_stmt = count_stmt.where(Site.id.in_(ctx.allowed_site_ids))
    if q:
        like = f"%{q.strip()}%"
        cond = Site.name.ilike(like) | Site.code.ilike(like)
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if status_filter:
        stmt = stmt.where(Site.status == status_filter)
        count_stmt = count_stmt.where(Site.status == status_filter)

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(Site.created_at.desc()).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([SiteOut.model_validate(r) for r in rows], total, params)


@router.post("", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
def create_site(
    payload: SiteCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("sites:create", require_tenant=True)),
    db: Session = Depends(get_db),
) -> SiteOut:
    tenant_id = ctx.require_tenant_id()
    normalized_code = payload.code.strip().upper()
    dup = db.execute(
        select(Site.id).where(Site.tenant_id == tenant_id, Site.code == normalized_code)
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError("Ya existe una sucursal con ese código en esta empresa.", code="SITE_CODE_EXISTS")

    site = Site(
        tenant_id=tenant_id,
        code=normalized_code,
        name=payload.name.strip(),
        address=payload.address.strip() if payload.address else None,
        timezone=payload.timezone.strip(),
    )
    db.add(site)
    db.flush()

    record_audit(
        db,
        action="site.created",
        resource_type="site",
        resource_id=site.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"code": site.code, "name": site.name},
    )
    db.flush()
    db.refresh(site)
    result = SiteOut.model_validate(site)
    db.commit()
    return result


@router.get("/{site_id}", response_model=SiteOut)
def get_site(
    site_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("sites:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> SiteOut:
    tenant_id = ctx.require_tenant_id()
    if ctx.allowed_site_ids is not None and site_id not in ctx.allowed_site_ids:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
    site = db.execute(
        select(Site).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).scalar_one_or_none()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")
    return SiteOut.model_validate(site)


@router.patch("/{site_id}", response_model=SiteOut)
def update_site(
    site_id: uuid.UUID,
    payload: SiteUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("sites:update", require_tenant=True)),
    db: Session = Depends(get_db),
) -> SiteOut:
    tenant_id = ctx.require_tenant_id()
    site = db.execute(
        select(Site).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).scalar_one_or_none()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(site, field_name, value)

    record_audit(
        db,
        action="site.updated",
        resource_type="site",
        resource_id=site.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.flush()
    db.refresh(site)
    result = SiteOut.model_validate(site)
    db.commit()
    return result


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(
    site_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("sites:delete", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    site = db.execute(
        select(Site).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).scalar_one_or_none()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")

    active_depts = int(
        db.execute(
            select(func.count())
            .select_from(Department)
            .where(
                Department.tenant_id == ctx.tenant_id,
                Department.site_id == site.id,
                Department.deleted_at.is_(None),
            )
        ).scalar_one()
    )
    if active_depts > 0:
        raise ConflictError(
            "No se puede eliminar una sucursal con departamentos activos.",
            code="SITE_HAS_ACTIVE_DEPARTMENTS",
        )

    site.deleted_at = utcnow()
    site.status = "inactive"
    record_audit(
        db,
        action="site.deleted",
        resource_type="site",
        resource_id=site.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.commit()
