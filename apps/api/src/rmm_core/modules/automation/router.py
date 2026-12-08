from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query, Request, status
from packaging.version import InvalidVersion, Version
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation.models import (
    AutomationJob,
    AutomationJobRun,
    AutomationPlaybook,
    AutomationScript,
)
from rmm_core.modules.automation.schemas import (
    AgentJobResultRequest,
    AgentPolledJobOut,
    AnsibleJobCreate,
    JobCreate,
    JobOut,
    JobRunOut,
    PlaybookCreate,
    PlaybookOut,
    ScriptCreate,
    ScriptOut,
)
from rmm_core.modules.automation.service import (
    ensure_job_in_scope,
    refresh_job_aggregate_status,
    scope_jobs,
)
from rmm_core.modules.devices.models import Device
from rmm_core.modules.devices.scope import apply_device_scope
from rmm_core.modules.identity.dependencies import require_permission
from rmm_core.modules.monitoring.router import _authenticate_agent_request
from rmm_core.shared import ansible, job_signing, patching, winget
from rmm_core.shared.db import get_db
from rmm_core.shared.errors import AuthorizationError, ConflictError, DomainError, NotFoundError
from rmm_core.shared.http import client_ip
from rmm_core.shared.pagination import PageParams, PaginatedResponse, build_paginated
from rmm_core.shared.security import SecurityContext

router = APIRouter(tags=["Automation Engine"])

BULK_APPROVAL_THRESHOLD = 5
JOB_SIGNATURE_TTL_SECONDS = 300

logger = logging.getLogger(__name__)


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


def _sign_dispatch(
    device_id: uuid.UUID,
    run: AutomationJobRun,
    job: AutomationJob,
    script: AutomationScript | None,
    now: datetime,
    window_end: datetime | None = None,
) -> AgentPolledJobOut:
    """Bind everything the agent will execute to one signature (ADR-0007, ADR-0008)."""
    payload: dict[str, object] = {
        "run_id": str(run.id),
        "job_id": str(job.id),
        "device_id": str(device_id),
        "kind": job.kind,
        "timeout_seconds": job.timeout_seconds,
        "expires_at": int(now.timestamp()) + JOB_SIGNATURE_TTL_SECONDS,
    }
    if job.kind == "software":
        # Typed action: no script body ever travels for software jobs.
        payload["script_name"] = job.name
        payload["software"] = {
            "operation": job.action.get("operation", ""),
            "package_id": job.action.get("package_id", ""),
            "version": job.action.get("version") or "",
        }
    elif job.kind == "patch":
        reboot = job.action.get("reboot_policy", "never")
        payload["script_name"] = job.name
        payload["patch"] = {
            "kbs": list(job.action.get("kbs") or []),
            "classifications": list(job.action.get("classifications") or []),
            "reboot_policy": reboot,
            # The agent never reboots after the approved window closes.
            "reboot_deadline": int(window_end.timestamp()) if (window_end and reboot != "never") else 0,
        }
    elif job.kind == "ansible":
        # The approved playbook snapshot travels inside the signature (ADR-0012).
        payload["script_name"] = job.name
        payload["ansible"] = {
            "playbook_name": job.action.get("playbook_name", ""),
            "body": job.action.get("body", ""),
            "sha256": job.action.get("sha256", ""),
            "check_mode": bool(job.action.get("check_mode", False)),
            "variables": job.action.get("variables") or {},
        }
    else:
        if script is None:
            raise DomainError("Script del job no encontrado.", code="SCRIPT_NOT_FOUND")
        payload.update(
            {
                "script_name": script.name,
                "shell": script.shell,
                "body": script.body,
                "sha256_hash": script.sha256_hash,
                "parameters": job.parameters,
            }
        )
    signed_payload, signature = job_signing.sign_job(payload)
    return AgentPolledJobOut(run_id=run.id, signed_payload=signed_payload, signature=signature)


# Oldest agent that understands each typed job kind.
_MIN_AGENT_VERSION = {
    "software": winget.MIN_AGENT_VERSION,
    "patch": patching.MIN_AGENT_VERSION,
    "ansible": ansible.MIN_AGENT_VERSION,
}
_KIND_LABEL = {
    "software": "acciones de software",
    "patch": "instalación de parches",
    "ansible": "playbooks de Ansible",
}


def _agent_supports(kind: str, agent_version: str) -> bool:
    minimum = _MIN_AGENT_VERSION.get(kind)
    if minimum is None:
        return True
    try:
        return Version(agent_version) >= Version(minimum)
    except InvalidVersion:
        return False


def _reject_unsupported_run(db: Session, run: AutomationJobRun, job: AutomationJob, device: Device, now: datetime) -> None:
    """Fail a typed run on an agent too old to understand it (fail closed)."""
    run.status = "failed"
    run.exit_code = -1
    run.stderr = (
        f"El agente {device.agent_version} no soporta {_KIND_LABEL.get(job.kind, job.kind)}; "
        f"actualícelo a {_MIN_AGENT_VERSION.get(job.kind, '')} o superior."
    )
    run.started_at = now
    run.finished_at = now
    db.flush()
    refresh_job_aggregate_status(db, job)
    record_audit(
        db,
        action="automation.job_run_unsupported_agent",
        resource_type="automation_job_run",
        resource_id=run.id,
        tenant_id=run.tenant_id,
        actor_type="system",
        outcome="failure",
        metadata={"job_id": str(job.id), "agent_version": device.agent_version},
    )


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
        ip_address=client_ip(request),
        metadata={"name": script.name, "shell": script.shell, "risk_level": script.risk_level, "sha256": digest},
    )
    db.flush()
    db.refresh(script)
    result = ScriptOut.model_validate(script)
    db.commit()
    return result


# =============================================================================
# Ansible playbooks for Linux endpoints (ADR-0012)
# =============================================================================


def _get_playbook(db: Session, tenant_id: uuid.UUID, playbook_id: uuid.UUID) -> AutomationPlaybook:
    playbook = db.execute(
        select(AutomationPlaybook).where(AutomationPlaybook.id == playbook_id, AutomationPlaybook.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if playbook is None:
        raise NotFoundError("Playbook no encontrado en este tenant.", code="PLAYBOOK_NOT_FOUND")
    return playbook


@router.get("/automation/playbooks", response_model=PaginatedResponse[PlaybookOut])
def list_playbooks(
    params: PageParams = Depends(),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[PlaybookOut]:
    tenant_id = ctx.require_tenant_id()
    base = select(AutomationPlaybook).where(AutomationPlaybook.tenant_id == tenant_id)
    total = int(db.execute(select(func.count()).select_from(base.subquery())).scalar_one())
    rows = db.execute(
        base.order_by(desc(AutomationPlaybook.created_at)).offset(params.offset).limit(params.page_size)
    ).scalars()
    return build_paginated([PlaybookOut.model_validate(r) for r in rows], total, params)


@router.post("/automation/playbooks", response_model=PlaybookOut, status_code=status.HTTP_201_CREATED)
def create_playbook(
    payload: PlaybookCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PlaybookOut:
    tenant_id = ctx.require_tenant_id()
    try:
        plays = ansible.validate_playbook(payload.body)
        ansible.validate_variables_schema(payload.variables_schema)
    except ansible.PlaybookError as exc:
        raise DomainError(str(exc), code="INVALID_PLAYBOOK") from exc
    digest = hashlib.sha256(payload.body.encode("utf-8")).hexdigest()
    playbook = AutomationPlaybook(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        body=payload.body,
        sha256_hash=digest,
        variables_schema=payload.variables_schema,
        timeout_seconds=payload.timeout_seconds,
        created_by_user_id=ctx.user_id,
    )
    db.add(playbook)
    db.flush()
    record_audit(
        db,
        action="automation.playbook_created",
        resource_type="automation_playbook",
        resource_id=playbook.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={"name": playbook.name, "sha256": digest, "plays": plays},
    )
    db.flush()
    db.refresh(playbook)
    result = PlaybookOut.model_validate(playbook)
    db.commit()
    return result


@router.get("/automation/playbooks/{playbook_id}", response_model=PlaybookOut)
def get_playbook(
    playbook_id: uuid.UUID,
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PlaybookOut:
    return PlaybookOut.model_validate(_get_playbook(db, ctx.require_tenant_id(), playbook_id))


@router.post("/automation/ansible-jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_ansible_job(
    payload: AnsibleJobCreate,
    request: Request,
    ctx: SecurityContext = Depends(require_permission("automation:write", require_tenant=True)),
    db: Session = Depends(get_db),
) -> JobOut:
    tenant_id = ctx.require_tenant_id()
    playbook = _get_playbook(db, tenant_id, payload.playbook_id)
    try:
        variables = ansible.validate_variables(playbook.variables_schema, payload.variables)
    except ansible.PlaybookError as exc:
        raise DomainError(str(exc), code="INVALID_PLAYBOOK_VARIABLES") from exc

    unique_ids = list(dict.fromkeys(payload.device_ids))
    devices = list(
        db.execute(
            apply_device_scope(
                select(Device).where(
                    Device.tenant_id == tenant_id,
                    Device.id.in_(unique_ids),
                    Device.revoked_at.is_(None),
                    Device.status != "revoked",
                ),
                ctx,
                Device.id,
            )
        ).scalars()
    )
    if len(devices) != len(unique_ids):
        raise DomainError(
            "Uno o más dispositivos objetivo no existen, pertenecen a otro tenant o están revocados.",
            code="INVALID_TARGET_DEVICES",
        )
    not_linux = sorted(d.hostname for d in devices if d.os_family != "linux")
    if not_linux:
        raise DomainError(
            f"Los playbooks de Ansible solo se ejecutan en Linux: {', '.join(not_linux)}.",
            code="UNSUPPORTED_TARGET_OS",
        )

    scheduled_for = payload.scheduled_for
    if scheduled_for is not None and scheduled_for.tzinfo is None:
        scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)
    mode = "Simulación" if payload.check_mode else "Ansible"
    # Every playbook run, check mode included, needs a second person (ADR-0012).
    job = AutomationJob(
        tenant_id=tenant_id,
        kind="ansible",
        script_id=None,
        action={
            "playbook_id": str(playbook.id),
            "playbook_name": playbook.name,
            "body": playbook.body,
            "sha256": playbook.sha256_hash,
            "check_mode": payload.check_mode,
            "variables": variables,
        },
        name=f"{mode}: {playbook.name}"[:160],
        parameters={},
        status="awaiting_approval",
        requires_approval=True,
        max_concurrency=payload.max_concurrency,
        timeout_seconds=playbook.timeout_seconds,
        scheduled_for=scheduled_for,
        created_by_user_id=ctx.user_id,
    )
    db.add(job)
    db.flush()
    for dev in devices:
        db.add(AutomationJobRun(tenant_id=tenant_id, job_id=job.id, device_id=dev.id, status="pending"))
    record_audit(
        db,
        action="automation.ansible_job_created",
        resource_type="automation_job",
        resource_id=job.id,
        tenant_id=tenant_id,
        actor_id=ctx.user_id,
        ip_address=client_ip(request),
        metadata={
            "playbook_id": str(playbook.id),
            "sha256": playbook.sha256_hash,
            "check_mode": payload.check_mode,
            "target_count": len(devices),
        },
    )
    db.flush()
    db.refresh(job)
    result = JobOut.model_validate(job)
    db.commit()
    return result


# =============================================================================
# Job Dispatcher, Policy & Approval Engine Endpoints
# =============================================================================


@router.get("/automation/jobs", response_model=PaginatedResponse[JobOut])
def list_jobs(
    params: PageParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status"),
    kind: str | None = Query(default=None, pattern="^(script|software|patch|ansible)$"),
    ctx: SecurityContext = Depends(require_permission("automation:read", require_tenant=True)),
    db: Session = Depends(get_db),
) -> PaginatedResponse[JobOut]:
    tenant_id = ctx.require_tenant_id()
    stmt = select(AutomationJob).where(AutomationJob.tenant_id == tenant_id)
    count_stmt = select(func.count()).select_from(AutomationJob).where(AutomationJob.tenant_id == tenant_id)
    stmt = scope_jobs(stmt, ctx)
    count_stmt = scope_jobs(count_stmt, ctx)
    if status_filter:
        stmt = stmt.where(AutomationJob.status == status_filter)
        count_stmt = count_stmt.where(AutomationJob.status == status_filter)
    if kind:
        stmt = stmt.where(AutomationJob.kind == kind)
        count_stmt = count_stmt.where(AutomationJob.kind == kind)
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
    ensure_job_in_scope(db, ctx, job_id)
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
            apply_device_scope(
                select(Device).where(
                    Device.tenant_id == tenant_id,
                    Device.id.in_(unique_device_ids),
                    Device.revoked_at.is_(None),
                    Device.status != "revoked",
                ),
                ctx,
                Device.id,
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
        ip_address=client_ip(request),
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
    ensure_job_in_scope(db, ctx, job_id)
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
            ip_address=client_ip(request),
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
        ip_address=client_ip(request),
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
    ensure_job_in_scope(db, ctx, job_id)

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
        ip_address=client_ip(request),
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
            .join(AutomationJob, AutomationJob.id == AutomationJobRun.job_id)
            .where(
                AutomationJobRun.tenant_id == device.tenant_id,
                AutomationJobRun.device_id == device.id,
                AutomationJobRun.status == "pending",
                AutomationJob.status.in_(("queued", "running")),
            )
            .order_by(AutomationJobRun.created_at.asc())
            .limit(20)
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

        script: AutomationScript | None = None
        window_end: datetime | None = None
        if job.kind in _MIN_AGENT_VERSION:
            if not _agent_supports(job.kind, device.agent_version):
                _reject_unsupported_run(db, run, job, device, now)
                continue
            window = job.action.get("window")
            if window:
                window_end = patching.open_window_end(window, now)
                if window_end is None:
                    # Outside the maintenance window: keep the run pending.
                    continue
        else:
            script = db.execute(
                select(AutomationScript).where(AutomationScript.id == job.script_id)
            ).scalar_one_or_none()
            if script is None:
                continue

        run.status = "running"
        run.started_at = now
        job.status = "running"
        dispatched.append(
            _sign_dispatch(device.id, run, job, script, now, window_end)
        )
        # One run per poll: the agent starts it right away, so started_at is a
        # reliable base for expiring runs that never report back.
        break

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
    if run.status != "running":
        raise ConflictError("La ejecución ya no acepta resultados.", code="JOB_RUN_NOT_RUNNING")

    job = db.execute(select(AutomationJob).where(AutomationJob.id == run.job_id)).scalar_one_or_none()

    run.status = payload.status
    run.exit_code = payload.exit_code
    run.stdout = payload.stdout
    run.stderr = payload.stderr
    run.finished_at = now
    if job is not None and job.kind == "software":
        outcome = payload.software
        if outcome is None or (
            outcome.operation != job.action.get("operation")
            or outcome.package_id.lower() != str(job.action.get("package_id", "")).lower()
        ):
            # A result that does not describe the dispatched action cannot verify it.
            run.status = "failed"
            mismatch = "Resultado de software ausente o no coincide con la acción."
            run.stderr = f"{run.stderr}\n{mismatch}" if run.stderr else mismatch
            run.result = {}
        else:
            run.result = {"software": outcome.model_dump(mode="json")}
    elif job is not None and job.kind == "patch":
        if payload.patch is None:
            run.status = "failed"
            missing = "Resultado de parches ausente."
            run.stderr = f"{run.stderr}\n{missing}" if run.stderr else missing
            run.result = {}
        else:
            run.result = {"patch": payload.patch.model_dump(mode="json")}
    elif job is not None and job.kind == "ansible":
        outcome_a = payload.ansible
        if outcome_a is None or (
            outcome_a.sha256 != job.action.get("sha256")
            or outcome_a.check_mode != bool(job.action.get("check_mode", False))
        ):
            # A result that does not describe the approved playbook cannot be trusted.
            run.status = "failed"
            mismatch = "Resultado de Ansible ausente o no coincide con el playbook aprobado."
            run.stderr = f"{run.stderr}\n{mismatch}" if run.stderr else mismatch
            run.result = {}
        else:
            run.result = {"ansible": outcome_a.model_dump(mode="json")}

    if job is not None:
        refresh_job_aggregate_status(db, job)

    record_audit(
        db,
        action="automation.job_run_completed",
        resource_type="automation_job_run",
        resource_id=run.id,
        tenant_id=device.tenant_id,
        actor_type="agent",
        actor_id=device.id,
        outcome="success" if payload.status == "succeeded" else "failure",
        ip_address=client_ip(request),
        metadata={"job_id": str(run.job_id), "exit_code": payload.exit_code, "status": payload.status},
    )
    db.flush()
    db.refresh(run)
    result = JobRunOut.model_validate(run)
    db.commit()
    return result
