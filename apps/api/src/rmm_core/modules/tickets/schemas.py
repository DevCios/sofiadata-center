from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rmm_core.shared.business_time import BusinessCalendar, CalendarError, parse_hhmm
from rmm_core.shared.patching import is_valid_timezone

Priority = Literal["low", "medium", "high", "critical"]
Status = Literal["new", "in_progress", "on_hold", "resolved", "closed"]


def _strip_required(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("El campo es obligatorio.")
    return value


class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=20_000)
    priority: Priority = "medium"
    requester: str = Field(default="", max_length=120)
    site_id: uuid.UUID | None = None
    device_id: uuid.UUID | None = None
    network_device_id: uuid.UUID | None = None
    assignee_user_id: uuid.UUID | None = None

    _title = field_validator("title")(_strip_required)

    @model_validator(mode="after")
    def _one_subject(self) -> TicketCreate:
        if self.device_id and self.network_device_id:
            raise ValueError("Un ticket se asocia a un equipo o a un dispositivo de red, no a ambos.")
        return self


class TicketUpdate(BaseModel):
    """Partial update. Send `assignee_user_id: null` to unassign."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=20_000)
    priority: Priority | None = None
    status: Status | None = None
    requester: str | None = Field(default=None, max_length=120)
    assignee_user_id: uuid.UUID | None = None


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=20_000)
    internal: bool = False

    _body = field_validator("body")(_strip_required)


class TicketOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    number: int
    title: str
    priority: str
    status: str
    source: str
    requester: str
    site_id: uuid.UUID | None
    site_name: str | None
    device_id: uuid.UUID | None
    device_name: str | None
    network_device_id: uuid.UUID | None
    network_device_name: str | None
    alert_id: uuid.UUID | None
    assignee_user_id: uuid.UUID | None
    assignee_name: str | None
    escalated_to_user_id: uuid.UUID | None
    escalation_level: int
    response_due_at: datetime
    resolution_due_at: datetime
    first_responded_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    sla_paused: bool
    response_breached: bool
    resolution_breached: bool
    created_at: datetime
    updated_at: datetime


class TicketEventOut(BaseModel):
    id: uuid.UUID
    kind: str
    author_user_id: uuid.UUID | None
    author_name: str | None
    body: str
    data: dict[str, Any]
    created_at: datetime


class TicketDetailOut(TicketOut):
    description: str
    alert_status: str | None
    events: list[TicketEventOut]


class TicketSummaryOut(BaseModel):
    open: int
    unassigned: int
    breached: int
    by_priority: dict[str, int]
    by_status: dict[str, int]


class AssigneeOut(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    role_code: str


class SlaTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    response_minutes: int = Field(ge=1, le=60 * 24 * 30)
    resolution_minutes: int = Field(ge=1, le=60 * 24 * 90)
    calendar: Literal["business", "24x7"] = "business"

    @model_validator(mode="after")
    def _ordered(self) -> SlaTarget:
        if self.resolution_minutes < self.response_minutes:
            raise ValueError("La resolución no puede vencer antes que la respuesta.")
        return self


class ServiceDeskSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(default="America/Lima", max_length=64)
    workdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], min_length=1, max_length=7)
    business_start: str = Field(default="08:00", pattern=r"^\d{2}:\d{2}$")
    business_end: str = Field(default="18:00", pattern=r"^\d{2}:\d{2}$")
    holidays: list[date] = Field(default_factory=list, max_length=200)
    targets: dict[Priority, SlaTarget]
    auto_ticket_critical_alerts: bool = False
    escalation_user_id: uuid.UUID | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        if not is_valid_timezone(value):
            raise ValueError("Zona horaria IANA no válida.")
        return value

    @model_validator(mode="after")
    def _calendar(self) -> ServiceDeskSettingsIn:
        from zoneinfo import ZoneInfo

        try:
            BusinessCalendar(
                tz=ZoneInfo(self.timezone),
                workdays=frozenset(self.workdays),
                start=parse_hhmm(self.business_start),
                end=parse_hhmm(self.business_end),
            )
        except CalendarError as exc:
            raise ValueError(str(exc)) from exc
        if set(self.targets) != {"low", "medium", "high", "critical"}:
            raise ValueError("Se requieren objetivos para las cuatro prioridades.")
        return self


class ServiceDeskSettingsOut(BaseModel):
    timezone: str
    workdays: list[int]
    business_start: str
    business_end: str
    holidays: list[str]
    targets: dict[str, dict[str, Any]]
    auto_ticket_critical_alerts: bool
    escalation_user_id: uuid.UUID | None
