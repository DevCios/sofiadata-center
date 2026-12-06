from __future__ import annotations

import logging
from datetime import datetime, timezone

from rmm_core.celery_app import celery_app
from rmm_core.modules.reporting.service import purge_expired_runs, run_due_schedules
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.rls import apply_rls_context

logger = logging.getLogger(__name__)


@celery_app.task(name="rmm_core.reports.run_due_schedules")
def run_report_schedules() -> int:
    """Generate the scheduled reports that are due (every minute)."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        generated = run_due_schedules(db, datetime.now(timezone.utc))
        db.commit()
    if generated:
        logger.info("Generated %d scheduled reports.", generated)
    return generated


@celery_app.task(name="rmm_core.reports.purge_expired")
def purge_expired_reports() -> int:
    """Delete generated reports past their retention (hourly)."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        removed = purge_expired_runs(db, datetime.now(timezone.utc))
        db.commit()
    if removed:
        logger.info("Purged %d expired reports.", removed)
    return removed
