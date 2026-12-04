from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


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
    started_at: datetime | None
    finished_at: datetime | None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    script_id: uuid.UUID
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
    job_id: uuid.UUID
    script_name: str
    shell: str
    body: str
    sha256_hash: str
    parameters: dict[str, Any]
    timeout_seconds: int


class AgentJobResultRequest(BaseModel):
    status: str = Field(pattern="^(succeeded|failed|timed_out)$")
    exit_code: int
    stdout: str = Field(default="", max_length=65536)
    stderr: str = Field(default="", max_length=65536)
