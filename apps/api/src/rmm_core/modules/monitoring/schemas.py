from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

MAX_SOFTWARE_ITEMS = 5000


class SoftwareItem(BaseModel):
    """One installed application reported by the agent (Etapa 6, S6.1)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=256)
    version: str = Field(default="", max_length=128)
    publisher: str = Field(default="", max_length=256)
    install_date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    architecture: str = Field(default="", pattern=r"^(x64|x86|arm64)?$")


class AgentInventoryRequest(BaseModel):
    hardware: dict[str, Any] = Field(default_factory=dict)
    software: list[SoftwareItem] = Field(default_factory=list, max_length=MAX_SOFTWARE_ITEMS)
    services: list[dict[str, Any]] = Field(default_factory=list)
    processes: list[dict[str, Any]] = Field(default_factory=list)
    windows_events: list[dict[str, Any]] = Field(default_factory=list)
    collected_at: datetime | None = None


class DeviceInventoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    device_id: uuid.UUID | None
    network_device_id: uuid.UUID | None = None
    hardware: dict[str, Any]
    software: list[dict[str, Any]]
    services: list[dict[str, Any]]
    processes: list[dict[str, Any]]
    windows_events: list[dict[str, Any]]
    collected_at: datetime
    updated_at: datetime


class AgentMetricsRequest(BaseModel):
    source: str = Field(default="agent_native", pattern="^(agent_native|zabbix_agent2)$")
    cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    ram_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    disk_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    net_rx_bytes: int = Field(default=0, ge=0)
    net_tx_bytes: int = Field(default=0, ge=0)
    process_count: int = Field(default=0, ge=0)
    service_down_count: int = Field(default=0, ge=0)
    critical_events_count: int = Field(default=0, ge=0)
    zabbix_items: dict[str, Any] | None = None
    collected_at: datetime | None = None


class AgentMetricsResponse(BaseModel):
    status: str = "ok"
    sample_id: uuid.UUID
    alerts_triggered: int
    alerts_resolved: int


class DeviceMetricSampleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    device_id: uuid.UUID | None
    network_device_id: uuid.UUID | None = None
    source: str
    cpu_percent: float
    ram_percent: float
    disk_percent: float
    net_rx_bytes: int
    net_tx_bytes: int
    process_count: int
    service_down_count: int
    critical_events_count: int
    collected_at: datetime


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    device_id: uuid.UUID | None
    network_device_id: uuid.UUID | None = None
    metric_name: str
    severity: str
    status: str
    title: str
    message: str
    metric_value: float
    threshold_value: float
    acknowledged_by_user_id: uuid.UUID | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CriticalDeviceOut(BaseModel):
    device_id: uuid.UUID | None
    network_device_id: uuid.UUID | None = None
    hostname: str
    status: str
    cpu_percent: float
    ram_percent: float
    disk_percent: float
    open_alerts_count: int
    collected_at: datetime
