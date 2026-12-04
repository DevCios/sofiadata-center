from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.tenants.models import Tenant
from rmm_core.modules.tenants.schemas import TenantCreate, TenantOut, TenantUpdate
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import ConflictError, NotFoundError
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(prefix="/tenants", tags=["Tenants"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.get("", response_model=PaginatedResponse[TenantOut])
def list_tenants(
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=100),
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: SecurityContext = Depends(require_permission("tenants:read")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[TenantOut]:
    stmt = select(Tenant).where(Tenant.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Tenant).where(Tenant.deleted_at.is_(None))

    if not ctx.is_platform_scope:
        stmt = stmt.where(Tenant.id == ctx.tenant_id)
        count_stmt = count_stmt.where(Tenant.id == ctx.tenant_id)

    if q:
        like = f"%{q.strip()}%"
        cond = Tenant.name.ilike(like) | Tenant.slug.ilike(like)
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if status_filter:
        stmt = stmt.where(Tenant.status == status_filter)
        count_stmt = count_stmt.where(Tenant.status == status_filter)

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(Tenant.created_at.desc()).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([TenantOut.model_validate(r) for r in rows], total, params)


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tenants:create")),
    db: Session = Depends(get_db),
) -> TenantOut:
    existing = db.execute(select(Tenant.id).where(Tenant.slug == payload.slug)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("Ya existe una empresa con ese slug.", code="TENANT_SLUG_EXISTS")

    tenant = Tenant(
        slug=payload.slug,
        name=payload.name.strip(),
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        tax_id=payload.tax_id.strip() if payload.tax_id else None,
        settings=payload.settings,
        branding_overrides=payload.branding_overrides,
    )
    db.add(tenant)
    db.flush()

    record_audit(
        db,
        action="tenant.created",
        resource_type="tenant",
        resource_id=tenant.id,
        tenant_id=tenant.id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"slug": tenant.slug, "name": tenant.name},
    )
    db.flush()
    db.refresh(tenant)
    result = TenantOut.model_validate(tenant)
    db.commit()
    return result


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(
    tenant_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("tenants:read")),
    db: Session = Depends(get_db),
) -> TenantOut:
    if not ctx.is_platform_scope and ctx.tenant_id != tenant_id:
        raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")
    tenant = db.execute(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.deleted_at.is_(None))
    ).scalar_one_or_none()
    if tenant is None:
        raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")
    return TenantOut.model_validate(tenant)


@router.patch("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: uuid.UUID,
    payload: TenantUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("tenants:update")),
    db: Session = Depends(get_db),
) -> TenantOut:
    if not ctx.is_platform_scope and ctx.tenant_id != tenant_id:
        raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")
    tenant = db.execute(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.deleted_at.is_(None))
    ).scalar_one_or_none()
    if tenant is None:
        raise NotFoundError("Empresa no encontrada.", code="TENANT_NOT_FOUND")

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(tenant, field_name, value)

    record_audit(
        db,
        action="tenant.updated",
        resource_type="tenant",
        resource_id=tenant.id,
        tenant_id=tenant.id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.flush()
    db.refresh(tenant)
    result = TenantOut.model_validate(tenant)
    db.commit()
    return result
