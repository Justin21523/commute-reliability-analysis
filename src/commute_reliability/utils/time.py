from __future__ import annotations

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo


def parse_iso_datetime(value: str, *, default_tz: ZoneInfo) -> datetime:
    """
    Parse an ISO datetime string.

    - If no timezone is provided, interpret it as `default_tz`.
    - Always return an aware datetime in UTC.
    """
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return dt.astimezone(timezone.utc)


def parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(hour=int(hh), minute=int(mm))

