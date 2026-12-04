from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation.models import AutomationJob, AutomationJobRun, AutomationScript
from rmm_core.modules.automation.schemas import (
    AgentJobResultRequest,
    AgentPolledJobOut,
    JobCreate,
    JobOut,
    JobRunOut,
    ScriptCreate,
    ScriptOut,
)
from rmm_core.modules.devices.models import Device
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.shared import job_signing
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, DomainError, NotFoundError
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Automation Engine"])

BULK_APPROVAL_THRESHOLD = 5
JOB_SIGNATURE_TTL_SECONDS = 300

logger = logging.getLogger(__name__)


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _validate_parameters(schema: dict, params: dict) -> None:
    """Validate job parameters against allowed keys/types declared in script parameters_schema."""
    if not schema:
        return
    allowed_keys = set(schema.keys())
    unknown = set(params.keys()) - allowed_keys
    if unknown:
        raise DomainError(
            f"Parámetros no permitidos por el esquema del script: {sorted(unknown)}",
            code="INVALID_SCRIPT_PARAMETERS",
        )
    for key, spec in schema.items():
        if isinstance(spec, dict) and spec.get("required") and key not in params:
            raise DomainError(f"Falta parámetro obligatorio: {key}", code="MISSING_SCRIPT_PARAMETER")


def _refresh_job_aggregate_status(db: Session, job: AutomationJob) -> None:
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


def _sign_dispatch(
    device_id: uuid.UUID,
    run: AutomationJobRun,
    job: AutomationJob,
    script: AutomationScript,
    now: datetime,
) -> AgentPolledJobOut:
    """Bind everything the agent will execute to one signature (ADR-0007)."""
    signed_payload, signature = job_signing.sign_job(
        {
            "run_id": str(run.id),
            "job_id": str(job.id),
            "device_id": str(device_id),
            "script_name": script.name,
            "shell": script.shell,
            "body": script.body,
            "sha256_hash": script.sha256_hash,
            "parameters": job.parameters,
            "timeout_seconds": job.timeout_seconds,
            "expires_at": int(now.timestamp()) + JOB_SIGNATURE_TTL_SECONDS,
        }
    )
    return AgentPolledJobOut(run_id=run.id, signed_payload=signed_payload, signature=signature)


# =============================================================================
# Script Library Endpoints (RBAC + RLS + Audit)
# =============================================================================


@router.get("/automation/scripts", response_model=PaginatedResponse[ScriptOut])
def list_scripts(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ScriptOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(AutomationScript).where(AutomationScript.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(AutomationScript).where(AutomationScript.tenant_id == tenant_id)
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(stmt.order_by(desc(AutomationScript.created_at)).offset(params.offset).limit(params.page_size)).scalars()
    )
    return build_paginated([ScriptOut.model_validate(r) for r in rows], total, params)


@router.post("/automation/scripts", response_model=ScriptOut, status_code=status.HTTP_201_CREATED)
def create_script(
    payload: ScriptCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> ScriptOut:
    tenant_id = ctx.require_tenant_id()
    body_bytes = payload.body.encode("utf-8")
    digest = hashlib.sha256(body_bytes).hexdigest()
    requires_approval = payload.requires_approval or payload.risk_level in ("high", "critical")

    script = AutomationScript(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        shell=payload.shell,  # nosec B604
        body=payload.body,
        sha256_hash=digest,
        parameters_schema=payload.parameters_schema,
        risk_level=payload.risk_level,
        requires_approval=requires_approval,
        timeout_seconds=payload.timeout_seconds,
        created_by_user_id=ctx.user_id,
    )
    db.add(script)
    db.flush()

    record_audit(
        db,
        action="automation.script_created",
        resource_type="automation_script",
        resource_id=script.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"name": script.name, "shell": script.shell, "risk_level": script.risk_level, "sha256": digest},
    )
    db.flush()
    db.refresh(script)
    result = ScriptOut.model_validate(script)
    db.commit()
    return result


# =============================================================================
# Job Dispatcher, Policy & Approval Engine Endpoints
# =============================================================================


@router.get("/automation/jobs", response_model=PaginatedResponse[JobOut])
def list_jobs(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[JobOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(AutomationJob).where(AutomationJob.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(AutomationJob).where(AutomationJob.tenant_id == tenant_id)
    if status_filter:
        stmt = stmt.where(AutomationJob.status == status_filter)
        count_stmt = count_stmt.where(AutomationJob.status == status_filter)
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(
        db.execute(stmt.order_by(desc(AutomationJob.created_at)).offset(params.offset).limit(params.page_size)).scalars()
    )
    return build_paginated([JobOut.model_validate(r) for r in rows], total, params)


@router.get("/automation/jobs/{job_id}/runs", response_model=list[JobRunOut])
def list_job_runs(
    job_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> list[JobRunOut]:
    tenant_id = ctx.require_tenant_id()
    job = db.execute(
        select(AutomationJob.id).where(AutomationJob.id == job_id, AutomationJob.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job de automatización no encontrado.", code="JOB_NOT_FOUND")
    rows = list(
        db.execute(
            select(AutomationJobRun)
            .where(AutomationJobRun.job_id == job_id, AutomationJobRun.tenant_id == tenant_id)
            .order_by(desc(AutomationJobRun.created_at))
        ).scalars()
    )
    return [JobRunOut.model_validate(r) for r in rows]


@router.post("/automation/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> JobOut:
    tenant_id = ctx.require_tenant_id()
    script = db.execute(
        select(AutomationScript).where(
            AutomationScript.id == payload.script_id,
            AutomationScript.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if script is None:
        raise NotFoundError("Script no encontrado en este tenant.", code="SCRIPT_NOT_FOUND")

    _validate_parameters(script.parameters_schema, payload.parameters)

    unique_device_ids = list(dict.fromkeys(payload.device_ids))
    devices = list(
        db.execute(
            select(Device).where(
                Device.tenant_id == tenant_id,
                Device.id.in_(unique_device_ids),
                Device.revoked_at.is_(None),
                Device.status != "revoked",
            )
        ).scalars()
    )
    if len(devices) != len(unique_device_ids):
        raise DomainError(
            "Uno o más dispositivos objetivo no existen, pertenecen a otro tenant o están revocados.",
            code="INVALID_TARGET_DEVICES",
        )

    now = datetime.now(timezone.utc)
    requires_approval = (
        script.requires_approval
        or script.risk_level in ("high", "critical")
        or len(unique_device_ids) > BULK_APPROVAL_THRESHOLD
        # The risk level is declared by the script author, so it cannot be trusted
        # on its own: creators without approval rights always need a second person.
        or not ctx.has_permission("automation:approve")
    )

    scheduled_for = payload.scheduled_for
    if scheduled_for is not None and scheduled_for.tzinfo is None:
        scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)

    if requires_approval:
        initial_status = "awaiting_approval"
    elif scheduled_for is not None and scheduled_for > now:
        initial_status = "scheduled"
    else:
        initial_status = "queued"

    job = AutomationJob(
        tenant_id=tenant_id,
        script_id=script.id,
        name=payload.name.strip(),
        parameters=payload.parameters,
        status=initial_status,
        requires_approval=requires_approval,
        max_concurrency=payload.max_concurrency,
        timeout_seconds=payload.timeout_seconds or script.timeout_seconds,
        scheduled_for=scheduled_for,
        created_by_user_id=ctx.user_id,
    )
    db.add(job)
    db.flush()

    for dev in devices:
        db.add(
            AutomationJobRun(
                tenant_id=tenant_id,
                job_id=job.id,
                device_id=dev.id,
                status="pending",
            )
        )

    record_audit(
        db,
        action="automation.job_created",
        resource_type="automation_job",
        resource_id=job.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={
            "name": job.name,
            "script_id": str(script.id),
            "target_count": len(devices),
            "status": initial_status,
            "requires_approval": requires_approval,
        },
    )
    db.flush()
    db.refresh(job)
    result = JobOut.model_validate(job)
    db.commit()
    return result


@router.post("/automation/jobs/{job_id}/approve", response_model=JobOut)
def approve_job(
    job_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:approve", require_tenant=True)),
    db: Session = Depends(get_db),
) -> JobOut:
    tenant_id = ctx.require_tenant_id()
    job = db.execute(
        select(AutomationJob).where(AutomationJob.id == job_id, AutomationJob.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job de automatización no encontrado.", code="JOB_NOT_FOUND")
    if job.status != "awaiting_approval":
        raise DomainError("El job no está pendiente de aprobación.", code="INVALID_JOB_STATE")

    if job.created_by_user_id == ctx.user_id:
        record_audit(
            db,
            action="automation.job_self_approval_denied",
            resource_type="automation_job",
            resource_id=job.id,
            tenant_id=tenant_id,
            actor_id=ctx.user_id,
            outcome="denied",
            ip_address=_client_ip(request),
        )
        db.commit()
        raise AuthorizationError(
            "El creador de un job no puede aprobarlo.",
            code="SELF_APPROVAL_FORBIDDEN",
        )

    now = datetime.now(timezone.utc)
    sched = job.scheduled_for
    if sched is not None and sched.tzinfo is None:
        sched = sched.replace(tzinfo=timezone.utc)

    job.approved_by_user_id = ctx.user_id
    job.approved_at = now
    job.status = "scheduled" if (sched is not None and sched > now) else "queued"

    record_audit(
        db,
        action="automation.job_approved",
        resource_type="automation_job",
        resource_id=job.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
        metadata={"new_status": job.status},
    )
    db.flush()
    db.refresh(job)
    result = JobOut.model_validate(job)
    db.commit()
    return result


@router.post("/automation/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    job_id: uuid.UUID,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> JobOut:
    tenant_id = ctx.require_tenant_id()
    job = db.execute(
        select(AutomationJob).where(AutomationJob.id == job_id, AutomationJob.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job de automatización no encontrado.", code="JOB_NOT_FOUND")

    now = datetime.now(timezone.utc)
    job.status = "canceled"
    job.canceled_at = now

    pending_runs = list(
        db.execute(
            select(AutomationJobRun).where(
                AutomationJobRun.job_id == job.id,
                AutomationJobRun.status == "pending",
            )
        ).scalars()
    )
    for run in pending_runs:
        run.status = "canceled"
        run.finished_at = now

    record_audit(
        db,
        action="automation.job_canceled",
        resource_type="automation_job",
        resource_id=job.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=_client_ip(request),
    )
    db.flush()
    db.refresh(job)
    result = JobOut.model_validate(job)
    db.commit()
    return result


# =============================================================================
# Agent Job Polling & Result Reporting (Ed25519 + Anti-Replay + Concurrency)
# =============================================================================


@router.post("/agent/jobs/poll", response_model=list[AgentPolledJobOut])
async def poll_agent_jobs(
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> list[AgentPolledJobOut]:
    device, _, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )

    if not job_signing.is_configured():
        logger.error("JOB_SIGNING_PRIVATE_KEY is not configured; no automation jobs dispatched.")
        return []

    pending_runs = list(
        db.execute(
            select(AutomationJobRun)
            .where(
                AutomationJobRun.tenant_id == device.tenant_id,
                AutomationJobRun.device_id == device.id,
                AutomationJobRun.status == "pending",
            )
            .order_by(AutomationJobRun.created_at.asc())
            .limit(5)
        ).scalars()
    )

    dispatched: list[AgentPolledJobOut] = []
    for run in pending_runs:
        job = db.execute(
            select(AutomationJob).where(
                AutomationJob.id == run.job_id,
                AutomationJob.tenant_id == device.tenant_id,
            )
        ).scalar_one_or_none()
        if job is None or job.status not in ("queued", "running"):
            continue

        # Enforce job max_concurrency
        running_count = int(
            db.execute(
                select(func.count())
                .select_from(AutomationJobRun)
                .where(
                    AutomationJobRun.job_id == job.id,
                    AutomationJobRun.status == "running",
                )
            ).scalar_one()
        )
        if running_count >= job.max_concurrency:
            continue

        script = db.execute(
            select(AutomationScript).where(AutomationScript.id == job.script_id)
        ).scalar_one_or_none()
        if script is None:
            continue

        run.status = "running"
        run.started_at = now
        job.status = "running"
        dispatched.append(
            _sign_dispatch(device.id, run, job, script, now)
        )

    db.commit()
    return dispatched


@router.post("/agent/jobs/{run_id}/result", response_model=JobRunOut)
async def report_agent_job_result(
    run_id: uuid.UUID,
    request: Request,
    x_device_id: str | None = Header(default=None, alias="X-Device-ID"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    x_nonce: str | None = Header(default=None, alias="X-Nonce"),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    db: Session = Depends(get_db),
) -> JobRunOut:
    device, raw_body, now = await _authenticate_agent_request(
        request, db, x_device_id, x_timestamp, x_nonce, x_signature
    )
    try:
        payload = AgentJobResultRequest.model_validate_json(raw_body)
    except Exception as exc:
        raise DomainError("Payload de resultado de job inválido.", code="INVALID_JOB_RESULT") from exc

    run = db.execute(
        select(AutomationJobRun).where(
            AutomationJobRun.id == run_id,
            AutomationJobRun.tenant_id == device.tenant_id,
            AutomationJobRun.device_id == device.id,
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundError("Ejecución de job no encontrada para este dispositivo.", code="JOB_RUN_NOT_FOUND")

    run.status = payload.status
    run.exit_code = payload.exit_code
    run.stdout = payload.stdout
    run.stderr = payload.stderr
    run.finished_at = now

    job = db.execute(select(AutomationJob).where(AutomationJob.id == run.job_id)).scalar_one_or_none()
    if job is not None:
        _refresh_job_aggregate_status(db, job)

    record_audit(
        db,
        action="automation.job_run_completed",
        resource_type="automation_job_run",
        resource_id=run.id,
        tenant_id=device.tenant_id,
        actor_type="agent",
        actor_id=device.id,
        outcome="success" if payload.status == "succeeded" else "failure",
        ip_address=_client_ip(request),
        metadata={"job_id": str(run.job_id), "exit_code": payload.exit_code, "status": payload.status},
    )
    db.flush()
    db.refresh(run)
    result = JobRunOut.model_validate(run)
    db.commit()
    return result
