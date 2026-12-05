"""Stage 7 S7.2: working-time arithmetic behind SLA deadlines."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest
from rmm_core.shared.business_time import (
    BusinessCalendar,
    CalendarError,
    add_business_minutes,
    business_minutes_between,
    parse_hhmm,
)

LIMA = ZoneInfo("America/Lima")  # UTC-5, no DST
NY = ZoneInfo("America/New_York")  # DST starts 2026-03-08


def cal(tz: ZoneInfo = LIMA, holidays: frozenset[date] = frozenset()) -> BusinessCalendar:
    return BusinessCalendar(tz=tz, workdays=frozenset(range(5)), start=time(8), end=time(18), holidays=holidays)


def local(tz: ZoneInfo, *args: int) -> datetime:
    return datetime(*args, tzinfo=tz)


def test_within_the_same_day() -> None:
    start = local(LIMA, 2026, 12, 7, 9, 0)  # Monday
    assert add_business_minutes(cal(), start, 90) == local(LIMA, 2026, 12, 7, 10, 30)


def test_rolls_over_the_weekend() -> None:
    friday = local(LIMA, 2026, 12, 4, 17, 30)
    assert add_business_minutes(cal(), friday, 60) == local(LIMA, 2026, 12, 7, 8, 30)


def test_skips_holidays() -> None:
    friday = local(LIMA, 2026, 12, 4, 17, 30)
    due = add_business_minutes(cal(holidays=frozenset({date(2026, 12, 7)})), friday, 60)
    assert due == local(LIMA, 2026, 12, 8, 8, 30)


def test_outside_hours_starts_at_next_opening() -> None:
    early = local(LIMA, 2026, 12, 7, 6, 0)
    assert add_business_minutes(cal(), early, 30) == local(LIMA, 2026, 12, 7, 8, 30)
    late = local(LIMA, 2026, 12, 7, 21, 0)
    assert add_business_minutes(cal(), late, 0) == local(LIMA, 2026, 12, 8, 8, 0)
    saturday = local(LIMA, 2026, 12, 5, 12, 0)
    assert add_business_minutes(cal(), saturday, 600) == local(LIMA, 2026, 12, 7, 18, 0)


def test_respects_daylight_saving_change() -> None:
    # Friday 17:00 EST (22:00 UTC) + 2 working hours = Monday 09:00 EDT (13:00 UTC).
    friday = local(NY, 2026, 3, 6, 17, 0)
    due = add_business_minutes(cal(NY), friday, 120)
    assert due == datetime(2026, 3, 9, 13, 0, tzinfo=timezone.utc)
    assert due.astimezone(NY).hour == 9


def test_input_in_other_zone_and_output_utc() -> None:
    start = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)  # 09:00 Lima
    due = add_business_minutes(cal(), start, 60)
    assert due.tzinfo == timezone.utc and due == datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)


def test_around_the_clock_when_no_calendar() -> None:
    friday = local(LIMA, 2026, 12, 4, 23, 0)
    assert add_business_minutes(None, friday, 120) == local(LIMA, 2026, 12, 5, 1, 0)
    assert business_minutes_between(None, friday, local(LIMA, 2026, 12, 5, 1, 0)) == 120


def test_minutes_between_counts_only_working_time() -> None:
    c = cal()
    friday = local(LIMA, 2026, 12, 4, 17, 0)
    monday = local(LIMA, 2026, 12, 7, 9, 0)
    assert business_minutes_between(c, friday, monday) == 120
    assert business_minutes_between(c, monday, friday) == 0
    # Round trip: adding what lies between gives back the end.
    assert add_business_minutes(c, friday, round(business_minutes_between(c, friday, monday))) == monday


def test_invalid_calendars_and_inputs() -> None:
    with pytest.raises(CalendarError):
        BusinessCalendar(tz=LIMA, workdays=frozenset(), start=time(8), end=time(18))
    with pytest.raises(CalendarError):
        BusinessCalendar(tz=LIMA, workdays=frozenset({0}), start=time(18), end=time(8))
    with pytest.raises(CalendarError):
        parse_hhmm("25:00")
    with pytest.raises(ValueError):
        add_business_minutes(cal(), datetime(2026, 12, 7, 9, 0), 10)  # naive
    only_monday_holidays = BusinessCalendar(
        tz=LIMA, workdays=frozenset({0}), start=time(8), end=time(18),
        holidays=frozenset(date.fromordinal(d) for d in range(date(2026, 1, 1).toordinal(), date(2030, 1, 1).toordinal())),
    )
    with pytest.raises(CalendarError):
        add_business_minutes(only_monday_holidays, local(LIMA, 2026, 1, 1, 9, 0), 10)
