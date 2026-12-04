from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class NormalizedMetrics:
    source: str
    cpu_percent: float
    ram_percent: float
    disk_percent: float
    net_rx_bytes: int
    net_tx_bytes: int
    process_count: int
    service_down_count: int
    critical_events_count: int
    raw_metrics: dict[str, Any]


class MonitoringProvider(Protocol):
    """Domain port for decoupled external monitoring engines (ADR-0006)."""

    provider_name: str

    def normalize_items(self, items: dict[str, Any]) -> NormalizedMetrics: ...


@dataclass(frozen=True)
class RemoteSessionLaunch:
    provider_name: str
    provider_configured: bool
    external_session_ref: str
    launch_url: str | None
    expires_at_epoch: int


class RemoteAccessProvider(Protocol):
    """Domain port for decoupled external remote-access engines such as MeshCentral (ADR-0006)."""

    provider_name: str

    def is_configured(self) -> bool: ...

    def create_session_launch(
        self,
        *,
        session_id: str,
        tenant_id: str,
        device_id: str,
        technician_id: str,
        mode: str,
        ttl_seconds: int,
    ) -> RemoteSessionLaunch: ...
