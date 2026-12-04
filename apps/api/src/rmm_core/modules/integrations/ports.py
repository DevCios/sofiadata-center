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
