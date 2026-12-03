from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def apply_rls_context(
    db: Session,
    *,
    tenant_id: uuid.UUID | None,
    is_platform_scope: bool,
) -> None:
    """Set transaction-local PostgreSQL RLS GUC settings (fail-closed by default).

    Uses set_config(..., true) so settings automatically reset when the
    transaction ends, preventing context leakage across pooled connections.
    """
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return

    db.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id) if tenant_id is not None else ""},
    )
    db.execute(
        text("SELECT set_config('app.is_platform_scope', :is_platform_scope, true)"),
        {"is_platform_scope": "true" if is_platform_scope else "false"},
    )
