"""Time helpers. The assistant's user is in US Eastern; due dates and 'today'
are reckoned in that timezone, not UTC."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


def now_utc():
    return datetime.now(timezone.utc)


def now_eastern():
    return now_utc().astimezone(EASTERN)


def today_eastern_str():
    """Today's date in US Eastern as YYYY-MM-DD (for due-date comparisons)."""
    return now_eastern().date().isoformat()
