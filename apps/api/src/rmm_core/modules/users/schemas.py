from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    role_code: str = Field(min_length=2, max_length=64)
    tenant_id: uuid.UUID | None = None
    allowed_site_ids: list[uuid.UUID] | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None
    role_code: str | None = Field(default=None, min_length=2, max_length=64)
    allowed_site_ids: list[uuid.UUID] | None = None


class UserMembershipOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID | None
    role_code: str
    role_name: str
    scope: str
    status: str
    allowed_site_ids: list[str] | None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    is_mfa_enabled: bool
    mfa_required: bool
    last_login_at: datetime | None
    created_at: datetime
    memberships: list[UserMembershipOut]


class RevokeSessionsOut(BaseModel):
    user_id: uuid.UUID
    revoked_sessions: int
