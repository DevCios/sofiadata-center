from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

KB_PATTERN = r"^KB\d{5,8}$"
HOTFIX_PATTERN = r"^[A-Za-z0-9-]{1,32}$"
MAX_PENDING_PATCHES = 1000
MAX_INSTALLED_PATCHES = 2000


class PendingPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kb: str | None = Field(default=None, pattern=KB_PATTERN)
    title: str = Field(min_length=1, max_length=512)
    classification: str | None = Field(default=None, max_length=128)
    severity: str | None = Field(default=None, max_length=32)
    update_id: str | None = Field(default=None, max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    is_downloaded: bool = False
    reboot_required: bool = False


class InstalledPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kb: str = Field(pattern=HOTFIX_PATTERN)
    description: str | None = Field(default=None, max_length=128)
    installed_on: date | None = None


class AgentPatchReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pending: list[PendingPatch] = Field(default_factory=list, max_length=MAX_PENDING_PATCHES)
    installed: list[InstalledPatch] = Field(default_factory=list, max_length=MAX_INSTALLED_PATCHES)
    reboot_required: bool = False
    scan_error: str | None = Field(default=None, max_length=1000)
    scanned_at: datetime | None = None


class DevicePatchStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: uuid.UUID
    pending: list[dict[str, Any]]
    installed: list[dict[str, Any]]
    pending_count: int
    reboot_required: bool
    scanned_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    updated_at: datetime
