"""Business-hours arithmetic for SLA deadlines (Stage 7 S7.2).

A calendar is a time zone, the working weekdays, one daily working interval
and a set of holidays. Working intervals are built from local wall-clock time
and converted to UTC day by day, so daylight-saving changes are respected.
All inputs and outputs are timezone-aware datetimes.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

# Safety bound: a calendar with no reachable working day must not loop forever.
_MAX_DAYS = 3 * 366


class CalendarError(ValueError):
    pass


@dataclass(frozen=True)
class BusinessCalendar:
    tz: ZoneInfo
    workdays: frozenset[int]  # Monday = 0 … Sunday = 6
    start: time
    end: time
    holidays: frozenset[date] = frozenset()

    def __post_init__(self) -> None:
        if not self.workdays or not self.workdays <= set(range(7)):
            raise CalendarError("Se necesita al menos un día laborable válido (0 = lunes … 6 = domingo).")
        if self.start >= self.end:
            raise CalendarError("La hora de inicio debe ser anterior a la de fin.")

    def is_working_day(self, day: date) -> bool:
        return day.weekday() in self.workdays and day not in self.holidays

    def _interval(self, day: date) -> tuple[datetime, datetime]:
        start = datetime.combine(day, self.start, tzinfo=self.tz).astimezone(timezone.utc)
        end = datetime.combine(day, self.end, tzinfo=self.tz).astimezone(timezone.utc)
        return start, end

    def intervals_from(self, moment: datetime) -> Iterator[tuple[datetime, datetime]]:
        """Working intervals (UTC) that end after `moment`, in order."""
        day = moment.astimezone(self.tz).date() - timedelta(days=1)
        for _ in range(_MAX_DAYS):
            if self.is_working_day(day):
                start, end = self._interval(day)
                if end > moment:
                    yield max(start, moment), end
            day += timedelta(days=1)
        raise CalendarError("El calendario no tiene días laborables en los próximos 3 años.")


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Se requiere una fecha con zona horaria.")
    return value.astimezone(timezone.utc)


def add_business_minutes(cal: BusinessCalendar | None, start: datetime, minutes: int) -> datetime:
    """The moment `minutes` working minutes after `start`. `None` means 24x7."""
    start = _aware(start)
    if minutes < 0:
        raise ValueError("minutes must be >= 0")
    if cal is None:
        return start + timedelta(minutes=minutes)
    remaining = timedelta(minutes=minutes)
    for begin, end in cal.intervals_from(start):
        span = end - begin
        if remaining <= span:
            # A deadline of zero minutes outside working hours lands on the next opening.
            return begin + remaining
        remaining -= span
    raise CalendarError("unreachable")  # pragma: no cover - intervals_from raises first


def business_minutes_between(cal: BusinessCalendar | None, start: datetime, end: datetime) -> float:
    """Working minutes in [start, end); 0 when end <= start."""
    start, end = _aware(start), _aware(end)
    if end <= start:
        return 0.0
    if cal is None:
        return (end - start).total_seconds() / 60
    total = timedelta()
    for begin, finish in cal.intervals_from(start):
        if begin >= end:
            break
        total += min(finish, end) - begin
    return total.total_seconds() / 60


def parse_hhmm(value: str) -> time:
    try:
        hours, minutes = value.split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as exc:
        raise CalendarError(f"Hora inválida: {value!r} (formato HH:MM).") from exc
