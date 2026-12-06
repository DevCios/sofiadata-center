from __future__ import annotations

import logging
from datetime import datetime, timezone

from rmm_core.celery_app import celery_app
from rmm_core.modules.assets.service import warranty_sweep
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.rls import apply_rls_context

logger = logging.getLogger(__name__)


@celery_app.task(name="rmm_core.assets.warranty_sweep")
def run_warranty_sweep() -> int:
    """Move asset warranty states as days pass and record new notices (hourly)."""
    with get_session_factory()() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        changed = warranty_sweep(db, datetime.now(timezone.utc))
        db.commit()
    if changed:
        logger.info("Warranty state changed on %d assets.", changed)
    return changed
