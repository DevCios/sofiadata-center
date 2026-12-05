"""SLA targets and deadline arithmetic for tickets (Stage 7 S7.2)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from rmm_core.modules.tickets.models import ServiceDeskSettings, Ticket
from rmm_core.shared.business_time import (
    BusinessCalendar,
    add_business_minutes,
    business_minutes_between,
    parse_hhmm,
)

# Defaults: critical runs around the clock; the rest counts working time only.
DEFAULT_TARGETS: dict[str, dict[str, Any]] = {
    "critical": {"response_minutes": 30, "resolution_minutes": 240, "calendar": "24x7"},
    "high": {"response_minutes": 60, "resolution_minutes": 480, "calendar": "business"},
    "medium": {"response_minutes": 240, "resolution_minutes": 1440, "calendar": "business"},
    "low": {"response_minutes": 480, "resolution_minutes": 2400, "calendar": "business"},
}


def effective_targets(settings: ServiceDeskSettings) -> dict[str, dict[str, Any]]:
    merged = {k: dict(v) for k, v in DEFAULT_TARGETS.items()}
    for priority, target in (settings.targets or {}).items():
        if priority in merged and isinstance(target, dict):
            merged[priority].update(target)
    return merged


def business_calendar(settings: ServiceDeskSettings) -> BusinessCalendar:
    return BusinessCalendar(
        tz=ZoneInfo(settings.timezone),
        workdays=frozenset(int(d) for d in settings.workdays),
        start=parse_hhmm(settings.business_start),
        end=parse_hhmm(settings.business_end),
        holidays=frozenset(date.fromisoformat(h) for h in settings.holidays or []),
    )


def calendar_for(settings: ServiceDeskSettings, priority: str) -> BusinessCalendar | None:
    """The calendar a priority's clock runs on; None means 24x7."""
    target = effective_targets(settings)[priority]
    return None if target.get("calendar") == "24x7" else business_calendar(settings)


def deadlines(settings: ServiceDeskSettings, priority: str, opened_at: datetime) -> tuple[datetime, datetime]:
    target = effective_targets(settings)[priority]
    cal = calendar_for(settings, priority)
    return (
        add_business_minutes(cal, opened_at, int(target["response_minutes"])),
        add_business_minutes(cal, opened_at, int(target["resolution_minutes"])),
    )


def _aware(value: datetime) -> datetime:
    """SQLite (unit tests) returns naive datetimes; everything stored is UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def shift_after_pause(settings: ServiceDeskSettings, ticket: Ticket, paused_at: datetime, now: datetime) -> None:
    """Move pending deadlines forward by the working time the ticket spent on hold.

    The remaining working time at the moment of the pause is re-applied from
    `now`. Deadlines already missed before the pause do not move.
    """
    cal = calendar_for(settings, ticket.priority)
    if ticket.first_responded_at is None and not ticket.response_breached:
        left = business_minutes_between(cal, paused_at, _aware(ticket.response_due_at))
        if left > 0:
            ticket.response_due_at = add_business_minutes(cal, now, round(left))
    if not ticket.resolution_breached:
        left = business_minutes_between(cal, paused_at, _aware(ticket.resolution_due_at))
        if left > 0:
            ticket.resolution_due_at = add_business_minutes(cal, now, round(left))
