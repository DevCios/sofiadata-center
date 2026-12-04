from __future__ import annotations

import uuid

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class MfaVerifyRequest(BaseModel):
    mfa_challenge_token: str = Field(min_length=16)
    # A 6-digit TOTP code or a recovery code such as "A1B2C3-D4E5F6".
    code: str = Field(min_length=6, max_length=32)


class MfaConfirmRequest(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class MembershipSummaryOut(BaseModel):
    tenant_id: uuid.UUID | None
    tenant_name: str | None
    role_code: str
    role_name: str
    scope: str
    permissions: list[str]


class AuthUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_mfa_enabled: bool
    mfa_required: bool
    memberships: list[MembershipSummaryOut]


class TokenResponse(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"  # noqa: S105
    expires_in: int = 0
    mfa_required_challenge: bool = False
    mfa_challenge_token: str | None = None
    mfa_setup_required: bool = False
    # Set when the session was opened with a recovery code: the console offers
    # to enrol a new authenticator, which also replaces the recovery codes.
    mfa_recovery_used: bool = False
    recovery_codes_remaining: int | None = None
    user: AuthUserOut | None = None


class MfaSetupResponse(BaseModel):
    secret: str
    provisioning_uri: str


class MfaConfirmResponse(BaseModel):
    is_mfa_enabled: bool
    recovery_codes: list[str]
