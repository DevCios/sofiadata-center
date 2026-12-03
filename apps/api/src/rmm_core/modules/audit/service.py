from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.models import AuditLog
from rmm_core.shared.errors import correlation_id_var
from rmm_core.shared.pagination import PageParams
from rmm_core.shared.security import SecurityContext

SENSITIVE_KEYS = frozenset(
    {"password", "password_hash", "token", "refresh_token", "access_token", "secret", "totp_secret"}
)


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    return {
        k: ("[REDACTED]" if k.lower() in SENSITIVE_KEYS else v)
        for k, v in metadata.items()
    }


def record_audit(
    db: Session,
    *,
    action: str,
    resource_type: str,
    outcome: str = "success",
    tenant_id: uuid.UUID | None = None,
    actor_type: str = "user",
    actor_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id_var.get() or str(uuid.uuid4()),
        ip_address=ip_address,
        metadata_=_sanitize_metadata(metadata),
    )
    db.add(entry)
    db.flush()
    return entry


def list_audit_logs(
    db: Session,
    *,
    ctx: SecurityContext,
    params: PageParams,
    action: str | None = None,
    resource_type: str | None = None,
    outcome: str | None = None,
    actor_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
    since: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    stmt = select(AuditLog)
    count_stmt = select(func.count()).select_from(AuditLog)

    if not ctx.is_platform_scope or ctx.tenant_id is not None:
        stmt = stmt.where(AuditLog.tenant_id == ctx.tenant_id)
        count_stmt = count_stmt.where(AuditLog.tenant_id == ctx.tenant_id)

    if action:
        stmt = stmt.where(AuditLog.action == action)
        count_stmt = count_stmt.where(AuditLog.action == action)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
        count_stmt = count_stmt.where(AuditLog.resource_type == resource_type)
    if outcome:
        stmt = stmt.where(AuditLog.outcome == outcome)
        count_stmt = count_stmt.where(AuditLog.outcome == outcome)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
        count_stmt = count_stmt.where(AuditLog.actor_id == actor_id)
    if correlation_id:
        stmt = stmt.where(AuditLog.correlation_id == correlation_id)
        count_stmt = count_stmt.where(AuditLog.correlation_id == correlation_id)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
        count_stmt = count_stmt.where(AuditLog.created_at >= since)

    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(AuditLog.created_at.desc())
            .offset(params.offset)
            .limit(params.page_size)
        ).scalars()
    )
    return rows, total
