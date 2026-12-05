from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rmm_core.shared import winget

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


# =============================================================================
# S6.2 — WinGet catalog and deployments
# =============================================================================


class CatalogItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_id: str = Field(pattern=winget.PACKAGE_ID_PATTERN)
    display_name: str = Field(min_length=2, max_length=160)
    pinned_version: str | None = Field(default=None, pattern=winget.VERSION_PATTERN)
    notes: str = Field(default="", max_length=1000)


class CatalogItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    package_id: str
    display_name: str
    pinned_version: str | None
    notes: str
    created_by_user_id: uuid.UUID | None
    created_at: datetime


class DeploymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_item_id: uuid.UUID
    operation: str = Field(pattern=winget.OPERATION_PATTERN)
    device_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    max_concurrency: int = Field(default=5, ge=1, le=50)
    scheduled_for: datetime | None = None


# Per-device states (stage-6 plan §3).
TARGET_STATES = ("pending", "running", "succeeded", "failed", "verified", "not_applicable", "canceled")


class DeploymentTargetOut(BaseModel):
    run_id: uuid.UUID
    device_id: uuid.UUID
    hostname: str
    state: str
    run_status: str
    detail: str
    installed_version: str
    started_at: datetime | None
    finished_at: datetime | None


class DeploymentOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    catalog_item_id: uuid.UUID
    job_id: uuid.UUID
    display_name: str
    operation: str
    package_id: str
    version: str | None
    job_status: str
    created_by_user_id: uuid.UUID
    approved_by_user_id: uuid.UUID | None
    created_at: datetime
    counts: dict[str, int]


class DeploymentDetailOut(DeploymentOut):
    targets: list[DeploymentTargetOut]
