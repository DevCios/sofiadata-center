from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rmm_core.shared import winget


class ScriptCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)
    shell: str = Field(default="pwsh", pattern="^(pwsh|sh)$")
    body: str = Field(min_length=1, max_length=65536)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = Field(default="low", pattern="^(low|medium|high|critical)$")
    requires_approval: bool = False
    timeout_seconds: int = Field(default=120, ge=10, le=3600)


class ScriptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    description: str
    shell: str
    body: str
    sha256_hash: str
    parameters_schema: dict[str, Any]
    risk_level: str
    requires_approval: bool
    timeout_seconds: int
    created_by_user_id: uuid.UUID | None
    created_at: datetime


class JobCreate(BaseModel):
    script_id: uuid.UUID
    name: str = Field(min_length=2, max_length=160)
    device_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    parameters: dict[str, Any] = Field(default_factory=dict)
    max_concurrency: int = Field(default=5, ge=1, le=50)
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)
    scheduled_for: datetime | None = None


class JobRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    job_id: uuid.UUID
    device_id: uuid.UUID
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    result: dict[str, Any]
    started_at: datetime | None
    finished_at: datetime | None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    kind: str
    script_id: uuid.UUID | None
    action: dict[str, Any]
    name: str
    parameters: dict[str, Any]
    status: str
    requires_approval: bool
    max_concurrency: int
    timeout_seconds: int
    scheduled_for: datetime | None
    created_by_user_id: uuid.UUID
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    canceled_at: datetime | None
    created_at: datetime


class AgentPolledJobOut(BaseModel):
    run_id: uuid.UUID
    signed_payload: str
    signature: str


class AgentSoftwareOutcome(BaseModel):
    """Structured result of a WinGet action, including the post-action check."""

    model_config = ConfigDict(extra="forbid")

    operation: str = Field(pattern=winget.OPERATION_PATTERN)
    package_id: str = Field(pattern=winget.PACKAGE_ID_PATTERN)
    code: str = Field(pattern=winget.OUTCOME_CODE_PATTERN)
    winget_exit_code: int = Field(default=0, ge=0, le=0xFFFFFFFF)
    # Post-action check (winget list): None when the check itself could not run.
    installed: bool | None = None
    installed_version: str = Field(default="", max_length=128)
    check_error: str = Field(default="", max_length=1024)


class AgentJobResultRequest(BaseModel):
    status: str = Field(pattern="^(succeeded|failed|timed_out)$")
    exit_code: int
    stdout: str = Field(default="", max_length=65536)
    stderr: str = Field(default="", max_length=65536)
    software: AgentSoftwareOutcome | None = None
