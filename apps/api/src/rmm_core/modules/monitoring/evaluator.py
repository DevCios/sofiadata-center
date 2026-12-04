from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.monitoring.models import Alert, DeviceMetricSample


@dataclass(frozen=True)
class ThresholdRule:
    metric_name: str
    label: str
    warning_threshold: float
    critical_threshold: float


DEFAULT_THRESHOLD_RULES: tuple[ThresholdRule, ...] = (
    ThresholdRule("cpu_percent", "CPU", warning_threshold=80.0, critical_threshold=90.0),
    ThresholdRule("ram_percent", "Memoria RAM", warning_threshold=85.0, critical_threshold=92.0),
    ThresholdRule("disk_percent", "Disco", warning_threshold=80.0, critical_threshold=90.0),
)


def evaluate_metric_alerts(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    device_id: uuid.UUID,
    hostname: str,
    sample: DeviceMetricSample,
) -> tuple[int, int]:
    """Evaluate default resource thresholds and create/update/auto-resolve alerts.

    Returns (alerts_triggered, alerts_resolved).
    """
    triggered = 0
    resolved = 0
    now = datetime.now(timezone.utc)

    values: dict[str, float] = {
        "cpu_percent": sample.cpu_percent,
        "ram_percent": sample.ram_percent,
        "disk_percent": sample.disk_percent,
    }

    for rule in DEFAULT_THRESHOLD_RULES:
        val = values[rule.metric_name]
        existing = db.execute(
            select(Alert).where(
                Alert.tenant_id == tenant_id,
                Alert.device_id == device_id,
                Alert.metric_name == rule.metric_name,
                Alert.status.in_(("open", "acknowledged")),
            )
        ).scalar_one_or_none()

        if val >= rule.warning_threshold:
            severity = "critical" if val >= rule.critical_threshold else "warning"
            threshold = rule.critical_threshold if severity == "critical" else rule.warning_threshold
            title = f"{rule.label} en nivel {severity.upper()} en {hostname}"
            message = f"{rule.label} alcanzó {val:.1f}% (umbral {threshold:.1f}%)."

            if existing is None:
                db.add(
                    Alert(
                        tenant_id=tenant_id,
                        device_id=device_id,
                        metric_name=rule.metric_name,
                        severity=severity,
                        status="open",
                        title=title,
                        message=message,
                        metric_value=val,
                        threshold_value=threshold,
                    )
                )
                triggered += 1
            else:
                existing.severity = severity
                existing.title = title
                existing.message = message
                existing.metric_value = val
                existing.threshold_value = threshold
        elif existing is not None:
            existing.status = "resolved"
            existing.resolved_at = now
            resolved += 1

    db.flush()
    return triggered, resolved
