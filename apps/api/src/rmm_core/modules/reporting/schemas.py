from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rmm_core.shared.patching import is_valid_timezone

ReportType = Literal["availability", "patch_compliance", "inventory", "tickets_sla"]
ReportFormat = Literal["csv", "html"]
Frequency = Literal["daily", "weekly", "monthly"]


def _tz(value: str) -> str:
    if not is_valid_timezone(value):
        raise ValueError("Zona horaria IANA inválida.")
    return value


class ReportRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: ReportType
    format: ReportFormat = "html"
    site_id: uuid.UUID | None = None
    period_days: int = Field(default=30, ge=1, le=90)
    timezone: str = Field(default="America/Lima", max_length=64)

    _timezone = field_validator("timezone")(_tz)


class ReportRunOut(BaseModel):
    id: uuid.UUID
    schedule_id: uuid.UUID | None
    schedule_name: str | None
    report_type: str
    format: str
    title: str
    site_id: uuid.UUID | None
    site_name: str | None
    period_days: int | None
    status: str
    error: str | None
    period_start: datetime | None
    period_end: datetime | None
    file_name: str
    size_bytes: int
    sha256: str
    row_count: int
    summary: str
    requested_by_name: str | None
    created_at: datetime
    expires_at: datetime


class ReportScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    report_type: ReportType
    format: ReportFormat = "html"
    site_id: uuid.UUID | None = None
    frequency: Frequency
    hour: int = Field(default=7, ge=0, le=23)
    weekday: int = Field(default=0, ge=0, le=6)
    day_of_month: int = Field(default=1, ge=1, le=28)
    timezone: str = Field(default="America/Lima", max_length=64)
    enabled: bool = True

    _timezone = field_validator("timezone")(_tz)

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("El nombre es obligatorio.")
        return value


class ReportScheduleOut(BaseModel):
    id: uuid.UUID
    name: str
    report_type: str
    format: str
    site_id: uuid.UUID | None
    site_name: str | None
    frequency: str
    hour: int
    weekday: int
    day_of_month: int
    timezone: str
    enabled: bool
    owner_user_id: uuid.UUID | None
    owner_name: str | None
    next_run_at: datetime
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
