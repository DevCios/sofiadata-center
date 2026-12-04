from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID | None
    actor_type: str
    actor_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: uuid.UUID | None
    outcome: str
    correlation_id: str
    ip_address: str | None
    metadata: dict[str, Any] = Field(alias="metadata_")
    created_at: datetime

    @field_validator("ip_address", mode="before")
    @classmethod
    def _coerce_ip_address(cls, value: Any) -> str | None:
        if value is None:
            return None
        return str(value)
