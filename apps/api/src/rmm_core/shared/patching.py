"""Windows Update deployment rules and maintenance windows (S6.3, ADR-0008).

A maintenance window is a weekly schedule in its own IANA time zone. Patch jobs
are dispatched only while the window is open, and the agent may reboot only
before the window closes (the deadline travels in the signed payload).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Same rule as the patch scan report (software/schemas.py).
KB_PATTERN = r"^KB\d{5,8}$"

# Classifications that may be approved. Drivers and feature upgrades are out of
# scope for Stage 6 (stage-6 plan, section 2).
CLASSIFICATIONS = (
    "Critical Updates",
    "Security Updates",
    "Definition Updates",
    "Update Rollups",
    "Updates",
)

REBOOT_POLICIES = ("never", "if_required")

# Minimum agent version that installs Windows updates (typed `patch` jobs).
MIN_AGENT_VERSION = "0.6.0"

MAX_KBS = 50
MIN_WINDOW_MINUTES = 30
MAX_WINDOW_MINUTES = 720

# Outcome codes reported by the agent for a patch run.
PATCH_OUTCOME_PATTERN = r"^(ok|partial|not_applicable|failed|unavailable|invalid_action|timed_out)$"
REBOOT_STATUS_PATTERN = r"^(not_required|not_allowed|outside_window|scheduled|postponed|failed)$"
UPDATE_RESULT_PATTERN = r"^(succeeded|succeeded_with_errors|failed|aborted|not_started|in_progress)$"


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def window_snapshot(timezone: str, days: list[int], start: time, duration_minutes: int) -> dict[str, Any]:
    """Serialisable copy of a window, stored in the job so dispatch needs no other module."""
    return {
        "timezone": timezone,
        "days": sorted(set(days)),
        "start": start.strftime("%H:%M"),
        "duration_minutes": duration_minutes,
    }


def open_window_end(window: dict[str, Any], now: datetime) -> datetime | None:
    """End of the occurrence that contains `now` (UTC), or None when the window is closed.

    `days` are ISO weekdays of the local start (0 = Monday). An occurrence that
    starts late in the evening may run past midnight into the next day.
    """
    tz = ZoneInfo(str(window["timezone"]))
    hour, minute = (int(x) for x in str(window["start"]).split(":"))
    duration = timedelta(minutes=int(window["duration_minutes"]))
    days = {int(d) for d in window["days"]}
    local_now = now.astimezone(tz)
    for offset in (0, 1):
        day = (local_now - timedelta(days=offset)).date()
        if day.weekday() not in days:
            continue
        start = datetime.combine(day, time(hour, minute), tzinfo=tz)
        end = start + duration
        if start <= local_now < end:
            return end
    return None
