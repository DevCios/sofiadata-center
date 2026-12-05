from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EnrollmentTokenCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    site_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    max_uses: int = Field(default=1, ge=1, le=500)
    expires_in_hours: int = Field(default=24, ge=1, le=720)


class EnrollmentTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    name: str
    token_prefix: str
    max_uses: int
    uses_count: int
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class EnrollmentTokenCreatedOut(EnrollmentTokenOut):
    raw_token: str


class SupervisorComponentStatus(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    installed: bool = False
    running: bool = False
    version: str | None = Field(default=None, max_length=64)
    detail: str | None = Field(default=None, max_length=256)


class AgentEnrollRequest(BaseModel):
    enrollment_token: str = Field(min_length=16, max_length=256)
    hostname: str = Field(min_length=1, max_length=255)
    os_family: str = Field(pattern="^(windows|linux|macos)$")
    os_version: str = Field(default="", max_length=128)
    arch: str = Field(default="amd64", max_length=32)
    agent_version: str = Field(default="0.1.0", max_length=32)
    public_key_ed25519: str = Field(min_length=32, max_length=128)


class AgentEnrollResponse(BaseModel):
    device_id: uuid.UUID
    tenant_id: uuid.UUID
    heartbeat_interval_seconds: int = 30
    key_fingerprint: str
    job_signing_public_key: str | None = None


class AgentHeartbeatRequest(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)
    os_version: str | None = Field(default=None, max_length=128)
    agent_version: str = Field(default="0.1.0", max_length=32)
    uptime_seconds: int | None = Field(default=None, ge=0)
    components: list[SupervisorComponentStatus] = Field(default_factory=list)


class AgentHeartbeatResponse(BaseModel):
    status: str = "ok"
    server_time: datetime
    next_heartbeat_seconds: int = 30
    # True when this device is an enabled network probe (ADR-0009); only then
    # does the agent ask for its network configuration.
    network_probe: bool = False


class DeviceUpdate(BaseModel):
    site_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    hostname: str | None = Field(default=None, min_length=1, max_length=255)


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    hostname: str
    os_family: str
    os_version: str
    arch: str
    agent_version: str
    status: str
    key_fingerprint: str
    last_ip: str | None
    last_seen_at: datetime | None
    revoked_at: datetime | None
    supervisor_status: dict[str, Any]
    created_at: datetime
    updated_at: datetime
