"""Network device state and alert rules (Stage 7 S7.1, ADR-0009)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.devices.models import Device
from rmm_core.modules.monitoring.models import Alert
from rmm_core.modules.network.models import NetworkDevice, NetworkProbe, NetworkSample
from rmm_core.modules.network.schemas import AgentNetworkSample
from rmm_core.shared import netprobe

# Consecutive unreachable polls before a "down" alert opens (avoids flapping).
DOWN_AFTER_FAILURES = 2
SUPPLY_WARNING_PERCENT = 15.0
SUPPLY_CRITICAL_PERCENT = 5.0

_OPEN = ("open", "acknowledged")


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def probe_usable(probe: NetworkProbe | None, probe_device: Device | None) -> bool:
    return (
        probe is not None
        and probe.enabled
        and probe_device is not None
        and probe_device.revoked_at is None
        and probe_device.status != "revoked"
        and netprobe.version_at_least(probe_device.agent_version, netprobe.MIN_AGENT_VERSION)
    )


def effective_status(
    device: NetworkDevice, probe: NetworkProbe | None, probe_device: Device | None, now: datetime
) -> str:
    """What the console shows. A silent probe means "no probe", never "down"."""
    if not device.enabled:
        return "disabled"
    if not probe_usable(probe, probe_device):
        return "no_probe"
    if device.last_polled_at is None:
        return "unknown"
    stale_after = timedelta(seconds=device.poll_interval_seconds * netprobe.STALE_INTERVALS)
    if now - _utc(device.last_polled_at) > stale_after:
        return "no_probe"
    return device.status


@dataclass
class AlertCounts:
    triggered: int = 0
    resolved: int = 0


def _open_alert(db: Session, device: NetworkDevice, metric: str) -> Alert | None:
    return db.execute(
        select(Alert).where(
            Alert.tenant_id == device.tenant_id,
            Alert.network_device_id == device.id,
            Alert.metric_name == metric,
            Alert.status.in_(_OPEN),
        )
    ).scalar_one_or_none()


def _raise(
    db: Session,
    device: NetworkDevice,
    counts: AlertCounts,
    *,
    metric: str,
    severity: str,
    title: str,
    message: str,
    value: float,
    threshold: float,
) -> None:
    existing = _open_alert(db, device, metric)
    if existing is None:
        db.add(
            Alert(
                tenant_id=device.tenant_id,
                network_device_id=device.id,
                metric_name=metric,
                severity=severity,
                status="open",
                title=title,
                message=message,
                metric_value=value,
                threshold_value=threshold,
            )
        )
        counts.triggered += 1
        return
    existing.severity = severity
    existing.title = title
    existing.message = message
    existing.metric_value = value
    existing.threshold_value = threshold


def _clear(db: Session, device: NetworkDevice, counts: AlertCounts, metric: str, now: datetime) -> None:
    existing = _open_alert(db, device, metric)
    if existing is not None:
        existing.status = "resolved"
        existing.resolved_at = now
        counts.resolved += 1


def apply_sample(
    db: Session,
    device: NetworkDevice,
    probe: NetworkProbe,
    sample: AgentNetworkSample,
    collected_at: datetime,
    now: datetime,
) -> AlertCounts:
    """Store one poll result, update the latest state and evaluate alert rules."""
    counts = AlertCounts()
    snmp = sample.snmp
    snmp_ok = bool(snmp and snmp.ok)
    reachable = sample.reachable or snmp_ok
    was_down = device.status == "down"

    interfaces = snmp.interfaces if snmp_ok and snmp else []
    db.add(
        NetworkSample(
            tenant_id=device.tenant_id,
            network_device_id=device.id,
            probe_id=probe.id,
            collected_at=collected_at,
            reachable=reachable,
            latency_ms=sample.latency_ms,
            snmp_ok=snmp_ok,
            interfaces_up=sum(1 for i in interfaces if i.oper_status == "up"),
            interfaces_down=sum(1 for i in interfaces if i.oper_status == "down" and i.admin_status == "up"),
            in_errors=sum(i.in_errors for i in interfaces),
            out_errors=sum(i.out_errors for i in interfaces),
        )
    )

    device.last_polled_at = collected_at
    device.latency_ms = sample.latency_ms
    device.status = "up" if reachable else "down"
    errors = [e for e in (sample.error, snmp.error if snmp else "") if e]
    device.last_error = "; ".join(errors)[:1000] or None
    if reachable:
        device.last_up_at = collected_at
    if snmp_ok and snmp is not None:
        device.sys_name = snmp.sys_name
        device.sys_descr = snmp.sys_descr
        device.uptime_seconds = snmp.uptime_seconds
        device.interfaces = [i.model_dump() for i in snmp.interfaces]
        device.supplies = [s.model_dump() for s in snmp.supplies]
        device.ups = snmp.ups.model_dump() if snmp.ups else {}

    label = f"{device.name} ({device.address})"
    if not reachable:
        # Open the alert on the second consecutive failure only.
        if was_down or DOWN_AFTER_FAILURES <= 1:
            _raise(
                db, device, counts,
                metric="network_down", severity="critical",
                title=f"Dispositivo de red sin respuesta: {label}",
                message="No responde a ICMP ni a SNMP desde la sonda de su sucursal.",
                value=0.0, threshold=1.0,
            )
        return counts
    _clear(db, device, counts, "network_down", now)
    if not snmp_ok or snmp is None:
        return counts

    levels = [s.level_percent for s in snmp.supplies if s.level_percent is not None]
    lowest = min(levels) if levels else None
    if lowest is not None and lowest <= SUPPLY_WARNING_PERCENT:
        critical = lowest <= SUPPLY_CRITICAL_PERCENT
        _raise(
            db, device, counts,
            metric="supply_low", severity="critical" if critical else "warning",
            title=f"Consumible bajo en {label}",
            message=f"El consumible con menos nivel está al {lowest:.0f}%.",
            value=lowest, threshold=SUPPLY_CRITICAL_PERCENT if critical else SUPPLY_WARNING_PERCENT,
        )
    else:
        _clear(db, device, counts, "supply_low", now)

    if snmp.ups is not None and snmp.ups.on_battery:
        charge = snmp.ups.charge_percent
        _raise(
            db, device, counts,
            metric="ups_on_battery", severity="critical",
            title=f"UPS funcionando con batería: {label}",
            message="Sin suministro eléctrico" + (f"; carga {charge:.0f}%." if charge is not None else "."),
            value=charge if charge is not None else 0.0, threshold=100.0,
        )
    else:
        _clear(db, device, counts, "ups_on_battery", now)
    return counts


def availability(samples: list[NetworkSample]) -> float | None:
    if not samples:
        return None
    return round(100 * sum(1 for s in samples if s.reachable) / len(samples), 1)


def config_etag(parts: list[tuple[uuid.UUID, str, str, int, uuid.UUID | None, datetime | None]]) -> str:
    """Changes whenever a target or its credential changes, without hashing secrets."""
    digest = hashlib.sha256()
    for part in sorted(parts, key=lambda p: str(p[0])):
        digest.update(repr(part).encode("utf-8"))
    return digest.hexdigest()[:32]
