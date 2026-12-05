from __future__ import annotations

import logging
from datetime import datetime, timezone

from rmm_core.celery_app import celery_app
from rmm_core.modules.tickets.service import auto_tickets_for_alerts, sla_sweep
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.rls import apply_rls_context

logger = logging.getLogger(__name__)


@celery_app.task(name="rmm_core.tickets.sla_sweep")
def run_sla_sweep() -> int:
    """Flag missed SLA deadlines and escalate (every minute)."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        changed = sla_sweep(db, datetime.now(timezone.utc))
        db.commit()
    if changed:
        logger.warning("SLA breached on %d tickets.", changed)
    return changed


@celery_app.task(name="rmm_core.tickets.auto_tickets_for_alerts")
def run_auto_tickets() -> int:
    """Open tickets for new critical alerts where the tenant enabled it (every minute)."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        created = auto_tickets_for_alerts(db, datetime.now(timezone.utc))
        db.commit()
    if created:
        logger.info("Opened %d tickets from critical alerts.", created)
    return created
