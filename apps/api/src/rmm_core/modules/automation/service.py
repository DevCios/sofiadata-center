from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation.models import AutomationJob, AutomationJobRun
from rmm_core.modules.devices.scope import StmtT, visible_device_ids
from rmm_core.shared.errors import NotFoundError
from rmm_core.shared.security import SecurityContext

# Time an agent gets beyond the job timeout to report a result.
STALE_RUN_GRACE_SECONDS = 120


def refresh_job_aggregate_status(db: Session, job: AutomationJob) -> None:
    runs = list(db.execute(select(AutomationJobRun).where(AutomationJobRun.job_id == job.id)).scalars())
    if not runs:
        return
    statuses = {r.status for r in runs}
    if statuses <= {"succeeded"}:
        job.status = "completed"
    elif statuses <= {"succeeded", "failed", "timed_out", "canceled"}:
        job.status = "completed_with_errors" if ("failed" in statuses or "timed_out" in statuses) else "canceled"
    elif "running" in statuses:
        job.status = "running"


def expire_stale_runs(db: Session, now: datetime) -> int:
    """Mark runs whose agent never reported back as timed_out."""
    rows = db.execute(
        select(AutomationJobRun, AutomationJob)
        .join(AutomationJob, AutomationJob.id == AutomationJobRun.job_id)
        .where(AutomationJobRun.status == "running", AutomationJobRun.started_at.is_not(None))
    ).all()
    touched: dict[object, AutomationJob] = {}
    expired = 0
    for run, job in rows:
        started = run.started_at
        if started is None:
            continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if started + timedelta(seconds=job.timeout_seconds + STALE_RUN_GRACE_SECONDS) > now:
            continue
        run.status = "timed_out"
        run.exit_code = 124
        run.stderr = run.stderr or "El agente no reportó resultado dentro del tiempo límite."
        run.finished_at = now
        touched[job.id] = job
        expired += 1
        record_audit(
            db,
            action="automation.job_run_expired",
            resource_type="automation_job_run",
            resource_id=run.id,
            tenant_id=run.tenant_id,
            actor_type="system",
            outcome="failure",
            metadata={"job_id": str(job.id)},
        )
    db.flush()
    for job in touched.values():
        refresh_job_aggregate_status(db, job)
    return expired


def scope_jobs(stmt: StmtT, ctx: SecurityContext) -> StmtT:
    """Site-restricted users only see jobs whose every target is visible to them."""
    scope = visible_device_ids(ctx)
    if scope is None:
        return stmt
    outside = select(AutomationJobRun.job_id).where(AutomationJobRun.device_id.not_in(scope))
    return stmt.where(AutomationJob.id.not_in(outside))


def ensure_job_in_scope(db: Session, ctx: SecurityContext, job_id: uuid.UUID) -> None:
    """Hide a job from a site-restricted user when any of its targets is outside their sites."""
    scope = visible_device_ids(ctx)
    if scope is None:
        return
    outside = db.execute(
        select(func.count())
        .select_from(AutomationJobRun)
        .where(AutomationJobRun.job_id == job_id, AutomationJobRun.device_id.not_in(scope))
    ).scalar_one()
    if outside:
        raise NotFoundError("Job de automatización no encontrado.", code="JOB_NOT_FOUND")
