from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rmm_core.shared import patching, winget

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


# =============================================================================
# S6.3 — Maintenance windows and Windows Update deployments
# =============================================================================


class MaintenanceWindowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)
    days_of_week: list[int] = Field(min_length=1, max_length=7)
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    duration_minutes: int = Field(ge=patching.MIN_WINDOW_MINUTES, le=patching.MAX_WINDOW_MINUTES)

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        if not patching.is_valid_timezone(value):
            raise ValueError("Zona horaria desconocida (use un nombre IANA, p. ej. America/Lima).")
        return value

    @field_validator("days_of_week")
    @classmethod
    def _valid_days(cls, value: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in value):
            raise ValueError("Los días van de 0 (lunes) a 6 (domingo).")
        return sorted(set(value))


class MaintenanceWindowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    timezone: str
    days_of_week: list[int]
    start_time: time
    duration_minutes: int
    created_at: datetime
    is_open_now: bool = False


class PatchDeploymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=160)
    kbs: list[str] = Field(default_factory=list, max_length=patching.MAX_KBS)
    classifications: list[str] = Field(default_factory=list, max_length=len(patching.CLASSIFICATIONS))
    device_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    site_id: uuid.UUID | None = None
    maintenance_window_id: uuid.UUID | None = None
    reboot_policy: str = Field(default="never", pattern=r"^(never|if_required)$")
    max_concurrency: int = Field(default=10, ge=1, le=50)

    @field_validator("kbs")
    @classmethod
    def _valid_kbs(cls, value: list[str]) -> list[str]:
        normalized = [kb.strip().upper() for kb in value]
        bad = [kb for kb in normalized if not re.fullmatch(patching.KB_PATTERN, kb)]
        if bad:
            raise ValueError(f"KB inválidos: {', '.join(bad)} (formato KB1234567).")
        return sorted(set(normalized))

    @field_validator("classifications")
    @classmethod
    def _valid_classifications(cls, value: list[str]) -> list[str]:
        bad = [c for c in value if c not in patching.CLASSIFICATIONS]
        if bad:
            raise ValueError(f"Clasificaciones no permitidas: {', '.join(bad)}.")
        return sorted(set(value))

    @model_validator(mode="after")
    def _targets_and_scope(self) -> PatchDeploymentCreate:
        if not self.kbs and not self.classifications:
            raise ValueError("Indique al menos un KB o una clasificación.")
        if bool(self.device_ids) == bool(self.site_id):
            raise ValueError("Indique equipos o una sucursal, no ambos.")
        if self.reboot_policy != "never" and self.maintenance_window_id is None:
            raise ValueError("Permitir reinicios exige una ventana de mantenimiento.")
        return self


class PatchUpdateResultOut(BaseModel):
    kb: str | None
    title: str
    result: str


class PatchTargetOut(BaseModel):
    run_id: uuid.UUID
    device_id: uuid.UUID
    hostname: str
    state: str
    run_status: str
    detail: str
    reboot_status: str
    updates: list[PatchUpdateResultOut]
    pending_count: int | None
    started_at: datetime | None
    finished_at: datetime | None


class PatchDeploymentOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    job_id: uuid.UUID
    name: str
    kbs: list[str]
    classifications: list[str]
    reboot_policy: str
    maintenance_window_id: uuid.UUID | None
    maintenance_window_name: str | None
    site_id: uuid.UUID | None
    job_status: str
    created_by_user_id: uuid.UUID
    approved_by_user_id: uuid.UUID | None
    created_at: datetime
    counts: dict[str, int]


class PatchDeploymentDetailOut(PatchDeploymentOut):
    targets: list[PatchTargetOut]


PATCH_TARGET_STATES = (
    "pending",
    "running",
    "verified",
    "reboot_pending",
    "not_applicable",
    "failed",
    "canceled",
)


# --- S6.4: patch compliance -------------------------------------------------


class ComplianceDeviceOut(BaseModel):
    device_id: uuid.UUID
    hostname: str
    site_id: uuid.UUID | None
    site_name: str | None
    status: str
    pending_count: int
    blocking_count: int
    reboot_required: bool
    scanned_at: datetime | None
    last_error: str | None
    reasons: list[str]


class ComplianceSiteSummary(BaseModel):
    site_id: uuid.UUID | None
    site_name: str | None
    total: int
    counts: dict[str, int]


class ComplianceReportOut(BaseModel):
    generated_at: datetime
    total: int
    compliance_percent: float | None
    counts: dict[str, int]
    sites: list[ComplianceSiteSummary]
    devices: list[ComplianceDeviceOut]
