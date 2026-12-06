from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Category = Literal["laptop", "desktop", "server", "network", "printer", "monitor", "phone", "peripheral", "other"]
Status = Literal["in_stock", "assigned", "in_repair", "retired"]


def _strip(value: str) -> str:
    return value.strip()


class AssetFields(BaseModel):
    """Everything about an asset except its status (changed with /status)."""

    model_config = ConfigDict(extra="forbid")

    asset_tag: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    category: Category = "other"
    manufacturer: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=120)
    serial_number: str = Field(default="", max_length=120)
    site_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    device_id: uuid.UUID | None = None
    network_device_id: uuid.UUID | None = None
    supplier: str = Field(default="", max_length=120)
    purchase_date: date | None = None
    purchase_cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    warranty_expires_on: date | None = None
    notes: str = Field(default="", max_length=4000)

    _strip_text = field_validator("asset_tag", "name", "manufacturer", "model", "serial_number", "supplier")(_strip)

    @field_validator("asset_tag", "name")
    @classmethod
    def _required(cls, value: str) -> str:
        if not value:
            raise ValueError("Campo obligatorio.")
        return value

    @model_validator(mode="after")
    def _check(self) -> AssetFields:
        if self.device_id is not None and self.network_device_id is not None:
            raise ValueError("Un activo se enlaza con un equipo o con un equipo de red, no con ambos.")
        if self.purchase_date and self.warranty_expires_on and self.warranty_expires_on < self.purchase_date:
            raise ValueError("La garantía no puede vencer antes de la compra.")
        return self


class AssetCreate(AssetFields):
    status: Literal["in_stock", "assigned"] = "in_stock"
    assignee_name: str = Field(default="", max_length=120)
    assignee_email: EmailStr | Literal[""] = ""

    _strip_assignee = field_validator("assignee_name")(_strip)

    @model_validator(mode="after")
    def _assigned(self) -> AssetCreate:
        if self.status == "assigned" and not self.assignee_name:
            raise ValueError("Un activo asignado necesita responsable.")
        return self


class AssetUpdate(AssetFields):
    pass


class AssetStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status
    assignee_name: str = Field(default="", max_length=120)
    assignee_email: EmailStr | Literal[""] = ""
    note: str = Field(default="", max_length=500)

    _strip_assignee = field_validator("assignee_name", "note")(_strip)


class AssetOut(BaseModel):
    id: uuid.UUID
    asset_tag: str
    name: str
    category: str
    manufacturer: str
    model: str
    serial_number: str
    status: str
    site_id: uuid.UUID | None
    site_name: str | None
    department_id: uuid.UUID | None
    department_name: str | None
    device_id: uuid.UUID | None
    device_hostname: str | None
    network_device_id: uuid.UUID | None
    network_device_name: str | None
    assignee_name: str
    assignee_email: str
    supplier: str
    purchase_date: date | None
    purchase_cost: Decimal | None
    warranty_expires_on: date | None
    warranty_state: str
    warranty_days_left: int | None
    notes: str
    retired_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AssetEventOut(BaseModel):
    id: uuid.UUID
    kind: str
    author_name: str | None
    data: dict[str, Any]
    created_at: datetime


class AssetDetailOut(AssetOut):
    events: list[AssetEventOut]


class AssetSummaryOut(BaseModel):
    total: int
    by_status: dict[str, int]
    warranty_expiring: int
    warranty_expired: int
    warranty_notice_days: int


class LinkCandidateOut(BaseModel):
    kind: Literal["device", "network_device"]
    id: uuid.UUID
    name: str
    site_id: uuid.UUID | None
    site_name: str | None
