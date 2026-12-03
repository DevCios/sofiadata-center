from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from rmm_core.modules.audit.schemas import AuditLogOut
from rmm_core.modules.audit.service import list_audit_logs
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.shared.db import get_db
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(prefix="/audit-logs", tags=["Audit"])


@router.get("", response_model=PaginatedResponse[AuditLogOut])
def get_audit_logs(
    params: PageParams = Depends(),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    actor_id: uuid.UUID | None = Query(default=None),
    correlation_id: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    ctx: SecurityContext = Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AuditLogOut]:
    rows, total = list_audit_logs(
        db,
        ctx=ctx,
        params=params,
        action=action,
        resource_type=resource_type,
        outcome=outcome,
        actor_id=actor_id,
        correlation_id=correlation_id,
        since=since,
    )
    items = [AuditLogOut.model_validate(row) for row in rows]
    return build_paginated(items, total, params)
