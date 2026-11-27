"""Night windows and rounding, shared by the generator, the quality gate and scoring."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

NIGHT_START = time(22, 0)
NIGHT_END = time(6, 0)


def window(morning: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """The night ending on `morning`, as UTC instants.

    UTC matters: Python subtracts two datetimes that share a zone by wall clock, which
    would report 480 minutes for a night that really lasted 420 or 540.
    """
    start = datetime.combine(morning - timedelta(days=1), NIGHT_START, tz)
    end = datetime.combine(morning, NIGHT_END, tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def minutes(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds() // 60)


def last_completed_morning(as_of: datetime, tz: ZoneInfo) -> date:
    """The morning of the most recent night that had ended by `as_of`."""
    if as_of.utcoffset() is None:
        raise ValueError("as_of needs a UTC offset")
    local = as_of.astimezone(tz)
    return local.date() if local.time() >= NIGHT_END else local.date() - timedelta(days=1)


def round1(value: float | Decimal) -> float:
    """One decimal, halves away from zero. Built-in round() turns 20.05 into 20.0."""
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
