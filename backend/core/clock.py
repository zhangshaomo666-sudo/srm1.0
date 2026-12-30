"""Shared UTC storage timestamps and Asia/Shanghai business date boundaries."""

from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BUSINESS_TIMEZONE_NAME = "Asia/Shanghai"
try:
    BUSINESS_TZ = ZoneInfo(BUSINESS_TIMEZONE_NAME)
except ZoneInfoNotFoundError:
    BUSINESS_TZ = timezone(timedelta(hours=8), name=BUSINESS_TIMEZONE_NAME)


def utc_now() -> datetime:
    """Store UTC without a timezone suffix because SQLite uses naive timestamps."""
    return datetime.now(UTC).replace(tzinfo=None)


def business_today() -> date:
    """Return the current calendar date in Asia/Shanghai."""
    return datetime.now(BUSINESS_TZ).date()


def business_day_utc_bounds(start_day: date, end_day: date) -> tuple[datetime, datetime]:
    """Return [start_utc, end_utc_exclusive) naive UTC bounds for Asia/Shanghai dates."""
    start_local = datetime.combine(start_day, time.min, tzinfo=BUSINESS_TZ)
    end_local_exclusive = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=BUSINESS_TZ)
    return (
        start_local.astimezone(UTC).replace(tzinfo=None),
        end_local_exclusive.astimezone(UTC).replace(tzinfo=None),
    )
