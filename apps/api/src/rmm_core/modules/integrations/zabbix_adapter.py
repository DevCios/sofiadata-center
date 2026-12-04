from __future__ import annotations

from typing import Any

from rmm_core.modules.integrations.ports import NormalizedMetrics


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return default


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


class ZabbixAgent2Adapter:
    """Adapter translating Zabbix Agent 2 item keys into canonical RMM telemetry (ADR-0006).

    Does NOT import or link any Zabbix AGPLv3 code; operates purely on standard
    JSON key/value metric payloads reported by the independent Zabbix Agent 2 service
    or monitoring bridge.
    """

    provider_name = "zabbix_agent2"

    def normalize_items(self, items: dict[str, Any]) -> NormalizedMetrics:
        cpu = _to_float(
            items.get("system.cpu.util")
            or items.get("system.cpu.util[,idle]")
            or items.get("cpu_percent")
        )
        ram = _to_float(items.get("vm.memory.size[pused]") or items.get("ram_percent"))
        disk = _to_float(
            items.get("vfs.fs.size[C:,pused]")
            or items.get("vfs.fs.size[/,pused]")
            or items.get("disk_percent")
        )
        net_rx = _to_int(items.get("net.if.in[total]") or items.get("net_rx_bytes"))
        net_tx = _to_int(items.get("net.if.out[total]") or items.get("net_tx_bytes"))
        procs = _to_int(items.get("proc.num[]") or items.get("process_count"))
        svc_down = _to_int(items.get("service.down.count") or items.get("service_down_count"))
        crit_events = _to_int(
            items.get("eventlog.critical.count") or items.get("critical_events_count")
        )

        return NormalizedMetrics(
            source=self.provider_name,
            cpu_percent=max(0.0, min(100.0, cpu)),
            ram_percent=max(0.0, min(100.0, ram)),
            disk_percent=max(0.0, min(100.0, disk)),
            net_rx_bytes=max(0, net_rx),
            net_tx_bytes=max(0, net_tx),
            process_count=max(0, procs),
            service_down_count=max(0, svc_down),
            critical_events_count=max(0, crit_events),
            raw_metrics=dict(items),
        )
