from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult

from rmm_core.celery_app import celery_app
from rmm_core.modules.automation.models import AutomationJob
from rmm_core.modules.automation.service import expire_stale_runs
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.rls import apply_rls_context

logger = logging.getLogger(__name__)


@celery_app.task(name="rmm_core.automation.promote_due_scheduled_jobs")
def promote_due_scheduled_jobs() -> int:
    """Move scheduled automation jobs whose scheduled_for <= now into queued state."""
    now = datetime.now(timezone.utc)
    session_factory = get_session_factory()
    with session_factory() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        result = db.execute(
            update(AutomationJob)
            .where(
                AutomationJob.status == "scheduled",
                AutomationJob.scheduled_for.is_not(None),
                AutomationJob.scheduled_for <= now,
            )
            .values(status="queued")
        )
        promoted = int(cast("CursorResult[Any]", result).rowcount or 0)
        db.commit()
    if promoted > 0:
        logger.info("Promoted %d due scheduled automation jobs to queued.", promoted)
    return promoted


@celery_app.task(name="rmm_core.automation.expire_stale_job_runs")
def expire_stale_job_runs() -> int:
    """Time out running job runs whose agent never reported a result."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        expired = expire_stale_runs(db, datetime.now(timezone.utc))
        db.commit()
    if expired > 0:
        logger.warning("Expired %d automation job runs without agent result.", expired)
    return expired
