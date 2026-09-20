"""Tests for the reminder schedule maths in utils.clock."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from utils.clock import (
    EASTERN,
    apply_quiet_hours,
    format_eastern,
    in_quiet_hours,
    next_daily_fire,
    next_fire_after_send,
    next_interval_fire,
    next_nag_fire,
    parse_eastern,
    parse_time_of_day,
    reminder_fire_time,
    reminder_is_briefing,
    reminder_nag_count,
    reminder_nag_interval_minutes,
    reminder_nag_max,
    reminder_nags,
    reminder_schedule_kind,
)


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def _eastern(*args):
    return datetime(*args, tzinfo=EASTERN)


# --- parsing and formatting ---

def test_parse_eastern_reads_naive_time_as_eastern_not_utc():
    # September: Eastern is UTC-4, so 19:04 local is 23:04 UTC.
    assert parse_eastern("2026-09-19T19:04") == _utc(2026, 9, 19, 23, 4)


def test_parse_eastern_in_winter():
    # January: Eastern is UTC-5.
    assert parse_eastern("2026-01-15T19:04") == _utc(2026, 1, 16, 0, 4)


def test_parse_eastern_respects_an_explicit_offset():
    assert parse_eastern("2026-09-19T19:04:00+00:00") == _utc(2026, 9, 19, 19, 4)


def test_format_eastern():
    assert format_eastern(_utc(2026, 9, 19, 12, 0)) == "Saturday 2026-09-19 08:00 AM US Eastern"


def test_parse_time_of_day():
    assert parse_time_of_day("07:30") == (7, 30)
    assert parse_time_of_day("6am") is None
    assert parse_time_of_day("25:00") is None


# --- the bug: a naive Eastern reminder must not fire early ---

def test_naive_eastern_reminder_is_not_due_four_minutes_early():
    reminder = {"remind_at": "2026-09-19T19:04", "active": "true"}
    now = _utc(2026, 9, 19, 23, 0)  # 19:00 Eastern
    assert reminder_fire_time(reminder, now) > now


def test_naive_eastern_reminder_is_due_at_its_local_time():
    reminder = {"remind_at": "2026-09-19T19:04", "active": "true"}
    now = _utc(2026, 9, 19, 23, 4)  # 19:04 Eastern
    assert reminder_fire_time(reminder, now) == now


def test_naive_eastern_reminder_in_winter_is_due_five_hours_later():
    reminder = {"remind_at": "2026-01-15T19:04", "active": "true"}
    assert reminder_fire_time(reminder, _utc(2026, 1, 15, 23, 59)) == _utc(2026, 1, 16, 0, 4)


# --- quiet hours ---

def test_in_quiet_hours():
    assert in_quiet_hours(_eastern(2026, 9, 19, 23, 0))
    assert in_quiet_hours(_eastern(2026, 9, 19, 3, 0))
    assert not in_quiet_hours(_eastern(2026, 9, 19, 7, 0))
    assert not in_quiet_hours(_eastern(2026, 9, 19, 21, 59))


def test_quiet_hours_push_late_night_to_next_morning():
    pushed = apply_quiet_hours(_eastern(2026, 9, 19, 23, 30))
    assert pushed == _eastern(2026, 9, 20, 7, 0)


def test_quiet_hours_push_early_morning_to_same_morning():
    pushed = apply_quiet_hours(_eastern(2026, 9, 20, 3, 0))
    assert pushed == _eastern(2026, 9, 20, 7, 0)


def test_quiet_hours_leave_daytime_alone():
    noon = _eastern(2026, 9, 19, 12, 0)
    assert apply_quiet_hours(noon) == noon


def test_interval_reminder_gets_quiet_hours_push():
    # 6-hourly briefing whose next slot lands at 1 AM Eastern.
    previous = _eastern(2026, 9, 19, 19, 0)
    nxt = next_interval_fire(previous, 6, previous)
    assert nxt == _eastern(2026, 9, 20, 7, 0)


def test_once_and_daily_reminders_ignore_quiet_hours():
    # The user picked 02:00 on purpose, so it fires at 02:00.
    once = {"schedule_kind": "once", "next_fire_at": _eastern(2026, 9, 20, 2, 0).isoformat()}
    assert reminder_fire_time(once, _utc(2026, 9, 19, 12, 0)) == _eastern(2026, 9, 20, 2, 0)

    daily = {"schedule_kind": "daily", "time_of_day": "02:00"}
    nxt = next_fire_after_send(daily, _utc(2026, 9, 19, 12, 0), None)
    assert nxt == _eastern(2026, 9, 20, 2, 0)


# --- interval: no drift ---

def test_interval_does_not_drift_across_many_cycles():
    """Each run starts a few seconds late; the schedule must not slide."""
    start = _eastern(2026, 9, 19, 8, 0)
    fire_at = start
    for cycle in range(1, 40):
        # The run that sends this reminder begins 7 seconds after the minute.
        now = fire_at + timedelta(seconds=7)
        fire_at = next_interval_fire(fire_at, 6, now)
        if not (7 <= fire_at.astimezone(EASTERN).hour < 22):
            break
        assert fire_at.astimezone(EASTERN).minute == 0
    # Six-hourly from 08:00 with quiet hours still lands on the hour, never sliding.
    assert fire_at.astimezone(EASTERN).minute == 0


def test_interval_rolls_forward_past_a_long_outage():
    previous = _eastern(2026, 9, 19, 8, 0)
    now = _eastern(2026, 9, 19, 19, 30)  # 11.5 hours later
    assert next_interval_fire(previous, 2, now) == _eastern(2026, 9, 19, 20, 0)


def test_interval_accepts_decimal_hours():
    previous = _eastern(2026, 9, 19, 8, 0)
    assert next_interval_fire(previous, Decimal("0.5"), previous) == _eastern(2026, 9, 19, 8, 30)


# --- daily ---

def test_next_daily_fire_is_today_when_the_time_has_not_passed():
    now = _eastern(2026, 9, 19, 6, 0)
    assert next_daily_fire("08:00", None, now) == _eastern(2026, 9, 19, 8, 0)


def test_next_daily_fire_is_tomorrow_once_the_time_has_passed():
    now = _eastern(2026, 9, 19, 8, 0)
    assert next_daily_fire("08:00", None, now) == _eastern(2026, 9, 20, 8, 0)


def test_next_daily_fire_keeps_local_time_across_the_dst_change():
    # DST ends Sunday 2026-11-01: 08:00 goes from UTC-4 to UTC-5.
    saturday = _eastern(2026, 10, 31, 9, 0)
    nxt = next_daily_fire("08:00", None, saturday)
    assert nxt == _utc(2026, 11, 1, 13, 0)
    assert nxt.astimezone(EASTERN).strftime("%H:%M") == "08:00"


def test_next_daily_fire_honours_days_of_week():
    # Saturday 2026-09-19 -> next Monday.
    now = _eastern(2026, 9, 19, 9, 0)
    nxt = next_daily_fire("08:00", ["mon", "wed"], now)
    assert nxt == _eastern(2026, 9, 21, 8, 0)


def test_next_daily_fire_same_day_when_the_day_matches_and_time_is_ahead():
    now = _eastern(2026, 9, 19, 6, 0)  # Saturday
    assert next_daily_fire("08:00", ["sat"], now) == _eastern(2026, 9, 19, 8, 0)


# --- legacy row interpretation ---

def test_legacy_one_off_uses_remind_at_as_eastern():
    reminder = {"remind_at": "2026-09-19T19:04"}
    assert reminder_fire_time(reminder, _utc(2026, 9, 19, 12, 0)) == _utc(2026, 9, 19, 23, 4)


def test_legacy_one_off_already_sent_never_fires_again():
    reminder = {"remind_at": "2026-09-19T19:04", "last_sent": "2026-09-19T23:05:00+00:00"}
    assert reminder_fire_time(reminder, _utc(2026, 9, 20, 12, 0)) is None


def test_legacy_recurring_row_is_due_one_interval_after_last_send():
    reminder = {
        "interval_hours": Decimal("6"),
        "last_sent": _eastern(2026, 9, 19, 8, 0).isoformat(),
        "description": "Daily briefing: ...",
    }
    assert reminder_fire_time(reminder, _utc(2026, 9, 19, 12, 0)) == _eastern(2026, 9, 19, 14, 0)


def test_legacy_recurring_row_with_no_interval_defaults_to_one_hour():
    reminder = {"last_sent": _eastern(2026, 9, 19, 8, 0).isoformat()}
    assert reminder_fire_time(reminder, _utc(2026, 9, 19, 12, 0)) == _eastern(2026, 9, 19, 9, 0)


def test_legacy_recurring_row_never_sent_is_due_now():
    now = _eastern(2026, 9, 19, 12, 0)
    assert reminder_fire_time({"interval_hours": 6}, now) == now


def test_legacy_recurring_row_counts_as_a_briefing():
    assert reminder_is_briefing({"interval_hours": 6}) is True


def test_legacy_one_off_does_not_count_as_a_briefing():
    assert reminder_is_briefing({"remind_at": "2026-09-19T19:04"}) is False


def test_explicit_briefing_attribute_wins():
    assert reminder_is_briefing({"interval_hours": 6, "briefing": "false"}) is False
    assert reminder_is_briefing({"remind_at": "x", "briefing": "true"}) is True


def test_schedule_kind_inference():
    assert reminder_schedule_kind({"remind_at": "2026-09-19T19:04"}) == "once"
    assert reminder_schedule_kind({"interval_hours": 6}) == "interval"
    assert reminder_schedule_kind({"schedule_kind": "daily"}) == "daily"


def test_next_fire_after_send_for_a_one_off_is_none():
    assert next_fire_after_send({"schedule_kind": "once"}, _utc(2026, 9, 19), None) is None


# --- nag settings ---

def test_reminder_nags_only_for_once_and_daily():
    assert reminder_nags({"nag": "true", "schedule_kind": "once"})
    assert reminder_nags({"nag": "true", "schedule_kind": "daily"})
    # Interval reminders already repeat, so the flag means nothing there.
    assert not reminder_nags({"nag": "true", "schedule_kind": "interval"})
    assert not reminder_nags({"schedule_kind": "once"})
    assert not reminder_nags({"nag": "false", "schedule_kind": "once"})


def test_nag_settings_fall_back_to_the_defaults():
    plain = {"nag": "true", "schedule_kind": "once"}
    assert reminder_nag_interval_minutes(plain) == 5
    assert reminder_nag_max(plain) == 12
    assert reminder_nag_count(plain) == 0


def test_nag_settings_read_stored_values_including_decimals():
    stored = {"nag_interval_minutes": Decimal("2"), "nag_max": Decimal("4"), "nag_count": Decimal("3")}
    assert reminder_nag_interval_minutes(stored) == 2
    assert reminder_nag_max(stored) == 4
    assert reminder_nag_count(stored) == 3


def test_unusable_nag_settings_fall_back_rather_than_raise():
    junk = {"nag_interval_minutes": "soon", "nag_max": 0, "nag_count": "many"}
    assert reminder_nag_interval_minutes(junk) == 5
    assert reminder_nag_max(junk) == 12
    assert reminder_nag_count(junk) == 0


def test_next_nag_fire_is_one_interval_later_even_in_quiet_hours():
    night = datetime(2026, 9, 19, 3, 0, tzinfo=EASTERN).astimezone(timezone.utc)
    reminder = {"nag_interval_minutes": 5}
    assert next_nag_fire(reminder, night) == night + timedelta(minutes=5)
