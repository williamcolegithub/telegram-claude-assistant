"""Time helpers. The assistant's user is in US Eastern; due dates, 'today', and
reminder schedules are reckoned in that timezone, not UTC.

This module also owns the reminder schedule maths: every "when does this fire
next" question is answered here so the sender and the tools agree.
"""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

# Quiet hours in US Eastern. They apply only to interval reminders, which have
# no user-chosen time of day; once/daily reminders fire when the user asked.
QUIET_START_HOUR = 22
QUIET_END_HOUR = 7

# Day abbreviations used by daily reminders, indexed by date.weekday().
DAYS_OF_WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Default interval for a legacy recurring row that never stored one.
DEFAULT_INTERVAL_HOURS = 1

# Nagging: a reminder that comes back until the user dismisses it. The cap is a
# safety net, so a reminder the user never answers cannot run all night.
NAG_INTERVAL_MINUTES = 5
NAG_MIN_INTERVAL_MINUTES = 1
NAG_MAX_INTERVAL_MINUTES = 120
NAG_MAX_FOLLOW_UPS = 12
NAG_MIN_FOLLOW_UPS = 1
NAG_MAX_FOLLOW_UPS_LIMIT = 30

# Only once and daily reminders nag; interval reminders already repeat.
NAG_SCHEDULE_KINDS = ("once", "daily")

LOCAL_TIME_FORMAT = "%A %Y-%m-%d %I:%M %p US Eastern"


def now_utc():
    return datetime.now(timezone.utc)


def now_eastern():
    return now_utc().astimezone(EASTERN)


def today_eastern_str():
    """Today's date in US Eastern as YYYY-MM-DD (for due-date comparisons)."""
    return now_eastern().date().isoformat()


def format_eastern(dt):
    """Render a UTC instant as a human-readable Eastern string for the user."""
    return dt.astimezone(EASTERN).strftime(LOCAL_TIME_FORMAT)


def parse_eastern(value):
    """Parse an ISO datetime as US Eastern local time, returning a UTC instant.

    A value that already carries an offset is respected as written.
    """
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=EASTERN)
    return parsed.astimezone(timezone.utc)


def parse_utc(value):
    """Parse a stored timestamp, treating a naive value as UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_time_of_day(value):
    """Parse an HH:MM 24-hour string, returning (hour, minute) or None if invalid."""
    try:
        parsed = datetime.strptime(value.strip(), "%H:%M")
    except (AttributeError, ValueError):
        return None
    return parsed.hour, parsed.minute


# ---------------------------------------------------------------------------
# Quiet hours
# ---------------------------------------------------------------------------


def in_quiet_hours(dt):
    """True when a UTC instant lands inside Eastern quiet hours."""
    hour = dt.astimezone(EASTERN).hour
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


def apply_quiet_hours(dt):
    """Push a UTC instant out of quiet hours to 07:00 Eastern the same morning."""
    if not in_quiet_hours(dt):
        return dt

    local = dt.astimezone(EASTERN)
    date = local.date()
    if local.hour >= QUIET_START_HOUR:
        date = date + timedelta(days=1)
    wake = datetime.combine(date, time(QUIET_END_HOUR, 0), tzinfo=EASTERN)
    return wake.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Next-fire calculations
# ---------------------------------------------------------------------------


def next_daily_fire(time_of_day, days_of_week, after):
    """First Eastern-local occurrence of time_of_day strictly after the UTC instant.

    days_of_week is an optional list of "mon".."sun"; empty means every day.
    Built in local time so daylight saving changes keep the wall-clock time.
    """
    parsed = parse_time_of_day(time_of_day)
    if not parsed:
        return None
    hour, minute = parsed
    allowed = {d.lower().strip() for d in (days_of_week or [])}

    local = after.astimezone(EASTERN)
    for offset in range(0, 8):
        date = (local + timedelta(days=offset)).date()
        if allowed and DAYS_OF_WEEK[date.weekday()] not in allowed:
            continue
        candidate = datetime.combine(date, time(hour, minute), tzinfo=EASTERN)
        candidate_utc = candidate.astimezone(timezone.utc)
        if candidate_utc > after:
            return candidate_utc
    return None


def next_interval_fire(previous, interval_hours, now):
    """Next interval slot after now, anchored to the schedule rather than the send.

    Advances the previous slot by whole intervals so a slow or late run never
    pushes the schedule forward. Quiet hours are applied to the result.
    """
    step = timedelta(hours=float(interval_hours))
    if step <= timedelta(0):
        step = timedelta(hours=DEFAULT_INTERVAL_HOURS)

    candidate = previous + step
    if candidate <= now:
        # Roll forward in whole steps to the first slot strictly after now.
        skipped = int((now - previous) / step)
        candidate = previous + (step * skipped)
        while candidate <= now:
            candidate += step

    return apply_quiet_hours(candidate)


# ---------------------------------------------------------------------------
# Reminder row interpretation (handles legacy rows that predate next_fire_at)
# ---------------------------------------------------------------------------


def reminder_schedule_kind(reminder):
    """Return "once", "daily", or "interval" for a reminder row, legacy included."""
    kind = reminder.get("schedule_kind")
    if kind in ("once", "daily", "interval"):
        return kind
    return "once" if reminder.get("remind_at") else "interval"


def reminder_is_briefing(reminder):
    """True when a reminder should get the full-context briefing prompt.

    Legacy recurring rows have no briefing attribute and counted as briefings,
    so they keep doing that. Legacy one-offs did not.
    """
    briefing = reminder.get("briefing")
    if briefing is not None:
        return briefing == "true"
    return reminder_schedule_kind(reminder) != "once"


def reminder_interval_hours(reminder):
    """The reminder's interval in hours, defaulting for legacy rows without one."""
    try:
        return float(reminder.get("interval_hours", DEFAULT_INTERVAL_HOURS))
    except (TypeError, ValueError):
        return float(DEFAULT_INTERVAL_HOURS)


def reminder_fire_time(reminder, now):
    """When this reminder is next due, as a UTC instant, or None if it never is.

    Migrated rows carry next_fire_at. Legacy rows are interpreted on the fly:
    a remind_at is Eastern local, and a recurring row is due one interval after
    its last send.
    """
    stored = reminder.get("next_fire_at")
    if stored:
        try:
            return parse_utc(stored)
        except ValueError:
            return None

    remind_at = reminder.get("remind_at")
    if remind_at:
        if reminder.get("last_sent"):
            return None
        try:
            return parse_eastern(remind_at)
        except ValueError:
            return None

    last_sent = reminder.get("last_sent")
    if not last_sent:
        return apply_quiet_hours(now)
    try:
        base = parse_utc(last_sent)
    except ValueError:
        return None
    return apply_quiet_hours(base + timedelta(hours=reminder_interval_hours(reminder)))


def reminder_nags(reminder):
    """True when this reminder repeats until the user dismisses it."""
    return (
        reminder.get("nag") == "true"
        and reminder_schedule_kind(reminder) in NAG_SCHEDULE_KINDS
    )


def _positive_int(value, default):
    """Read a stored number, falling back to the default for anything unusable."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def reminder_nag_interval_minutes(reminder):
    """Minutes between follow-ups for a nagging reminder."""
    return _positive_int(reminder.get("nag_interval_minutes"), NAG_INTERVAL_MINUTES)


def reminder_nag_max(reminder):
    """Maximum number of follow-ups after the first send."""
    return _positive_int(reminder.get("nag_max"), NAG_MAX_FOLLOW_UPS)


def reminder_nag_count(reminder):
    """Sends so far in the current nag cycle — 0 when the reminder is idle."""
    try:
        count = int(reminder.get("nag_count", 0))
    except (TypeError, ValueError):
        return 0
    return max(count, 0)


def next_nag_fire(reminder, now):
    """When the next follow-up of a nagging reminder is due.

    Quiet hours do not apply: the user chose the time, and the cap bounds the noise.
    """
    return now + timedelta(minutes=reminder_nag_interval_minutes(reminder))


def next_fire_after_send(reminder, now, fire_at):
    """The fire time that replaces fire_at once this reminder has been sent.

    Returns None for one-off reminders, which deactivate instead.
    """
    kind = reminder_schedule_kind(reminder)
    if kind == "once":
        return None
    if kind == "daily":
        return next_daily_fire(
            reminder.get("time_of_day", ""), reminder.get("days_of_week"), now
        )
    return next_interval_fire(fire_at, reminder_interval_hours(reminder), now)
