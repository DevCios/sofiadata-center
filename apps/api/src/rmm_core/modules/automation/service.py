from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation.models import AutomationJob, AutomationJobRun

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
