from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.departments.models import Department
from rmm_core.modules.departments.schemas import DepartmentCreate, DepartmentOut, DepartmentUpdate
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.sites.models import Site
from rmm_core.shared.db import get_db, utcnow
from rmm_core.shared.errors import ConflictError, NotFoundError
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Departments"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.get("/sites/{site_id}/departments", response_model=PaginatedResponse[DepartmentOut])
def list_departments(
    site_id: uuid.UUID,
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("departments:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[DepartmentOut]:
    tenant_id = ctx.require_tenant_id()
    site = db.execute(
        select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).scalar_one_or_none()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")

    stmt = select(Department).where(
        Department.tenant_id == ctx.tenant_id,
        Department.site_id == site_id,
        Department.deleted_at.is_(None),
    )
    count_stmt = (
        select(func.count())
        .select_from(Department)
        .where(
            Department.tenant_id == ctx.tenant_id,
            Department.site_id == site_id,
            Department.deleted_at.is_(None),
        )
    )
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(Department.created_at.desc()).offset(params.offset).limit(params.page_size)
        ).scalars()
    )
    return build_paginated([DepartmentOut.model_validate(r) for r in rows], total, params)


@router.post(
    "/sites/{site_id}/departments",
    response_model=DepartmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_department(
    site_id: uuid.UUID,
    payload: DepartmentCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("departments:create", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DepartmentOut:
    tenant_id = ctx.require_tenant_id()
    site = db.execute(
        select(Site.id).where(Site.id == site_id, Site.tenant_id == tenant_id, Site.deleted_at.is_(None))
    ).scalar_one_or_none()
    if site is None:
        raise NotFoundError("Sucursal no encontrada.", code="SITE_NOT_FOUND")

    normalized_code = payload.code.strip().upper()
    dup = db.execute(
        select(Department.id).where(
            Department.tenant_id == ctx.tenant_id,
            Department.site_id == site_id,
            Department.code == normalized_code,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(
            "Ya existe un departamento con ese código en esta sucursal.",
            code="DEPARTMENT_CODE_EXISTS",
        )

    dept = Department(
        tenant_id=ctx.tenant_id,
        site_id=site_id,
        code=normalized_code,
        name=payload.name.strip(),
    )
    db.add(dept)
    db.flush()

    record_audit(
        db,
        action="department.created",
        resource_type="department",
        resource_id=dept.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"site_id": str(site_id), "code": dept.code, "name": dept.name},
    )
    db.flush()
    db.refresh(dept)
    result = DepartmentOut.model_validate(dept)
    db.commit()
    return result


@router.patch("/departments/{department_id}", response_model=DepartmentOut)
def update_department(
    department_id: uuid.UUID,
    payload: DepartmentUpdate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("departments:update", require_tenant=True)),
    db: Session = Depends(get_db),
) -> DepartmentOut:
    tenant_id = ctx.require_tenant_id()
    dept = db.execute(
        select(Department).where(
            Department.id == department_id,
            Department.tenant_id == tenant_id,
            Department.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if dept is None:
        raise NotFoundError("Departamento no encontrado.", code="DEPARTMENT_NOT_FOUND")

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(dept, field_name, value)

    record_audit(
        db,
        action="department.updated",
        resource_type="department",
        resource_id=dept.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.flush()
    db.refresh(dept)
    result = DepartmentOut.model_validate(dept)
    db.commit()
    return result


@router.delete("/departments/{department_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_department(
    department_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("departments:delete", require_tenant=True)),
    db: Session = Depends(get_db),
) -> None:
    tenant_id = ctx.require_tenant_id()
    dept = db.execute(
        select(Department).where(
            Department.id == department_id,
            Department.tenant_id == tenant_id,
            Department.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if dept is None:
        raise NotFoundError("Departamento no encontrado.", code="DEPARTMENT_NOT_FOUND")

    dept.deleted_at = utcnow()
    dept.status = "inactive"
    record_audit(
        db,
        action="department.deleted",
        resource_type="department",
        resource_id=dept.id,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.commit()
