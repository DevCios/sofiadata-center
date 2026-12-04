from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult

from rmm_core.celery_app import celery_app
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.router import OFFLINE_THRESHOLD_SECONDS
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.rls import apply_rls_context

logger = logging.getLogger(__name__)


@celery_app.task(name="rmm_core.devices.mark_stale_devices_offline")
def mark_stale_devices_offline() -> int:
    """Mark online devices without recent heartbeat as offline."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=OFFLINE_THRESHOLD_SECONDS)
    session_factory = get_session_factory()
    with session_factory() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        result = db.execute(
            update(Device)
            .where(
                Device.status == "online",
                Device.revoked_at.is_(None),
                Device.last_seen_at.is_not(None),
                Device.last_seen_at < cutoff,
            )
            .values(status="offline")
        )
        updated = int(cast("CursorResult[Any]", result).rowcount or 0)
        db.commit()
    if updated > 0:
        logger.info("Marked %d stale devices as offline.", updated)
    return updated
