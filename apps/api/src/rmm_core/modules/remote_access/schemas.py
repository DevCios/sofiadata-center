from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RemoteAccessPolicyUpdate(BaseModel):
    require_user_consent: bool | None = None
    allow_unattended_access: bool | None = None
    allowed_modes: list[str] | None = None
    max_session_minutes: int | None = Field(default=None, ge=5, le=480)


class RemoteAccessPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    require_user_consent: bool
    allow_unattended_access: bool
    allowed_modes: list[str]
    max_session_minutes: int
    updated_at: datetime


class RemoteSessionCreate(BaseModel):
    device_id: uuid.UUID
    mode: str = Field(default="desktop", pattern="^(desktop|terminal|files)$")
    access_type: str = Field(default="attended", pattern="^(attended|unattended)$")
    reason: str = Field(min_length=3, max_length=300)


class RemoteSessionConsentRequest(BaseModel):
    approved: bool


class RemoteConsentPromptOut(BaseModel):
    session_id: uuid.UUID
    mode: str
    reason: str


class RemoteSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    device_id: uuid.UUID
    technician_user_id: uuid.UUID
    provider: str
    mode: str
    access_type: str
    status: str
    reason: str
    consent_required: bool
    consent_granted_at: datetime | None
    external_session_ref: str | None
    launch_url: str | None
    provider_configured: bool
    started_at: datetime | None
    ended_at: datetime | None
    expires_at: datetime
    created_at: datetime
