from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from handlers.scheduled_outbound import (
    MAX_SEND_ATTEMPTS,
    _build_context_prompt,
    _generate_message,
    lambda_handler,
)
from services.bedrock_client import FALLBACK_MESSAGE
from utils.clock import EASTERN, parse_utc

MODULE = "handlers.scheduled_outbound"

# Saturday 2026-09-19, 12:00 Eastern.
NOW = datetime(2026, 9, 19, 16, 0, tzinfo=timezone.utc)


def _eastern(*args):
    return datetime(*args, tzinfo=EASTERN)


def _reminder(phone="+15551234567", data_type="reminder#abc12345", **attrs):
    reminder = {
        "phone_number": phone,
        "data_type": data_type,
        "active": "true",
        "description": "Drink water",
    }
    reminder.update(attrs)
    return reminder


class Harness:
    """Collects the mocks the handler talks to, so tests can assert on them."""

    def __init__(self, mocks):
        self.__dict__.update(mocks)


@contextmanager
def harness(reminders, message="Time to drink some water!", claim=True, now=NOW):
    patches = {
        "reminders": patch(f"{MODULE}.get_active_reminders", return_value=reminders),
        "claim": patch(f"{MODULE}.claim_reminder", return_value=claim),
        "converse": patch(f"{MODULE}.converse", return_value=message),
        "sms": patch(f"{MODULE}.send_sms"),
        "telegram": patch(f"{MODULE}.send_telegram_message"),
        "save": patch(f"{MODULE}.save_message"),
        "last_sent": patch(f"{MODULE}.update_reminder_last_sent"),
        "update": patch(f"{MODULE}.update_user_data"),
        "now": patch(f"{MODULE}.now_utc", return_value=now),
        "profile": patch(f"{MODULE}.get_user_profile", return_value=None),
        "history": patch(f"{MODULE}.get_conversation_history", return_value=[]),
        "knowledge": patch(f"{MODULE}._load_user_knowledge", return_value=("", "")),
        "focus": patch(f"{MODULE}._load_today_focus", return_value=""),
    }
    started = {}
    try:
        for name, p in patches.items():
            started[name] = p.start()
        yield Harness(started)
    finally:
        for p in patches.values():
            p.stop()


# --- due / not due ---

def test_sends_a_due_reminder_over_sms():
    due = _reminder(
        phone="+15559999999",
        schedule_kind="daily",
        time_of_day="12:00",
        briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        result = lambda_handler({}, None)

    assert result == {"statusCode": 200, "remindersSent": 1}
    h.sms.assert_called_once_with("+15559999999", "Time to drink some water!")
    h.save.assert_called_once_with("+15559999999", "assistant", "Time to drink some water!")
    h.last_sent.assert_called_once_with("+15559999999", "reminder#abc12345")


def test_skips_a_reminder_that_is_not_due_yet():
    not_due = _reminder(
        schedule_kind="daily",
        time_of_day="18:00",
        next_fire_at=_eastern(2026, 9, 19, 18, 0).isoformat(),
    )
    with harness([not_due]) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 0
    h.claim.assert_not_called()
    h.sms.assert_not_called()


def test_routes_a_telegram_reminder():
    due = _reminder(
        phone="tg:987654321", schedule_kind="interval", interval_hours=6,
        briefing="false", next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 1
    # Interval reminders get no buttons.
    h.telegram.assert_called_once_with("987654321", "Time to drink some water!", None)
    h.sms.assert_not_called()


# --- claiming ---

def test_claim_conflict_is_skipped_without_sending():
    due = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([due], claim=False) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 0
    h.claim.assert_called_once()
    h.converse.assert_not_called()
    h.sms.assert_not_called()


def test_claim_writes_the_next_interval_slot_anchored_to_the_schedule():
    due = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=_eastern(2026, 9, 19, 12, 0).isoformat(),
    )
    # The run starts 7 seconds late; the next slot must still be 18:00, not 18:00:07.
    late = _eastern(2026, 9, 19, 12, 0, 7)
    with harness([due], now=late) as h:
        lambda_handler({}, None)

    user_id, data_type, expected, state = h.claim.call_args[0]
    assert (user_id, data_type) == ("+15551234567", "reminder#abc12345")
    assert expected == _eastern(2026, 9, 19, 12, 0).isoformat()
    assert parse_utc(state["next_fire_at"]) == _eastern(2026, 9, 19, 18, 0)
    assert "active" not in state


def test_one_off_reminder_is_deactivated_on_claim():
    due = _reminder(
        schedule_kind="once", remind_at="2026-09-19T12:00", one_off="true",
        briefing="false", next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        lambda_handler({}, None)

    state = h.claim.call_args[0][3]
    assert state["active"] == "false"
    assert state["schedule_kind"] == "once"


# --- legacy rows ---

def test_legacy_briefing_row_fires_and_is_migrated():
    legacy = _reminder(
        data_type="reminder#dailybrief",
        description="Daily briefing: what's on today",
        interval_hours=6,
        last_sent=_eastern(2026, 9, 19, 5, 0).isoformat(),
    )
    with harness([legacy]) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 1
    user_id, data_type, expected, state = h.claim.call_args[0]
    # Legacy rows are claimed on the absence of next_fire_at.
    assert expected is None
    assert state["schedule_kind"] == "interval"
    # No briefing attribute on a legacy recurring row means it is a briefing.
    assert state["briefing"] == "true"
    assert parse_utc(state["next_fire_at"]) == _eastern(2026, 9, 19, 17, 0)


def test_legacy_sort_key_reminder_is_handled():
    legacy = _reminder(data_type="reminder", interval_hours=6)
    with harness([legacy]) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 1
    assert h.claim.call_args[0][1] == "reminder"


def test_legacy_one_off_already_sent_does_not_fire_again():
    legacy = _reminder(
        remind_at="2026-09-19T08:00",
        last_sent=_eastern(2026, 9, 19, 8, 0).isoformat(),
    )
    with harness([legacy]) as h:
        assert lambda_handler({}, None)["remindersSent"] == 0
        h.claim.assert_not_called()


# --- failures ---

def test_one_failing_reminder_does_not_stop_the_next_one():
    failing = _reminder(
        phone="+15551111111", data_type="reminder#fail",
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    ok = _reminder(
        phone="+15552222222", data_type="reminder#ok",
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([failing, ok]) as h:
        h.sms.side_effect = [RuntimeError("telco down"), None]
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 1
    assert h.sms.call_count == 2
    assert h.sms.call_args_list[1][0][0] == "+15552222222"


def test_failed_send_restores_the_fire_time_and_counts_the_attempt():
    failing = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([failing]) as h:
        h.sms.side_effect = RuntimeError("telco down")
        lambda_handler({}, None)

    kwargs = h.update.call_args[1]
    assert kwargs["attempts"] == 1
    assert kwargs["active"] == "true"
    # Rewound so the next run retries rather than waiting a whole interval.
    assert kwargs["next_fire_at"] == NOW.isoformat()
    h.last_sent.assert_not_called()


def test_reminder_is_given_up_on_after_three_attempts():
    failing = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        attempts=MAX_SEND_ATTEMPTS - 1, next_fire_at=NOW.isoformat(),
    )
    with harness([failing]) as h:
        h.sms.side_effect = RuntimeError("telco down")
        lambda_handler({}, None)

    kwargs = h.update.call_args[1]
    assert kwargs["attempts"] == MAX_SEND_ATTEMPTS
    assert kwargs["active"] == "false"
    assert kwargs["status"] == "failed"


def test_successful_send_clears_a_previous_attempt_count():
    due = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        attempts=1, next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        lambda_handler({}, None)

    assert h.update.call_args[1]["attempts"] == 0


def test_missed_interval_slot_is_not_caught_up_during_quiet_hours():
    # Slot was 21:00 Eastern; the sender first sees it at 03:00 Eastern.
    missed = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=_eastern(2026, 9, 18, 21, 0).astimezone(timezone.utc).isoformat(),
    )
    with harness([missed], now=_eastern(2026, 9, 19, 3, 0).astimezone(timezone.utc)) as h:
        assert lambda_handler({}, None)["remindersSent"] == 0
    h.claim.assert_not_called()
    h.sms.assert_not_called()

    # At 07:00 Eastern quiet hours are over and it goes out.
    with harness([missed], now=_eastern(2026, 9, 19, 7, 0).astimezone(timezone.utc)) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1


def test_one_off_reminder_still_fires_during_quiet_hours():
    # The user chose this time explicitly, so quiet hours do not apply.
    early = _reminder(
        schedule_kind="once", remind_at="2026-09-19T05:30", one_off="true", briefing="false",
        next_fire_at=_eastern(2026, 9, 19, 5, 30).astimezone(timezone.utc).isoformat(),
    )
    with harness([early], now=_eastern(2026, 9, 19, 5, 30).astimezone(timezone.utc)) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1


def test_history_write_failing_after_delivery_does_not_trigger_a_resend():
    due = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        h.save.side_effect = RuntimeError("dynamo hiccup")
        result = lambda_handler({}, None)

    # Delivered once, counted as sent, and no failure state written for a retry.
    assert result["remindersSent"] == 1
    h.sms.assert_called_once()
    h.last_sent.assert_called_once()
    h.update.assert_not_called()


# --- message generation ---

@pytest.mark.parametrize("bad", [FALLBACK_MESSAGE, "", "   "])
def test_apology_and_empty_text_are_replaced_by_the_raw_reminder(bad):
    due = _reminder(schedule_kind="once", briefing="false", next_fire_at=NOW.isoformat())
    with harness([due], message=bad) as h:
        result = lambda_handler({}, None)

    assert result["remindersSent"] == 1
    h.sms.assert_called_once_with("+15551234567", "Reminder: Drink water")


def test_ordinary_reminder_gets_the_short_prompt():
    reminder = _reminder(description="Lift weights", briefing="false", user_name="Sam")
    with harness([]) as h:
        _generate_message(reminder, "+15551234567", "sms")

    prompt = h.converse.call_args[0][0]
    assert "Lift weights" in prompt
    assert "Sam" in prompt
    assert "focus on today" not in prompt
    assert "USER'S SAVED LISTS" not in prompt
    assert "RECENT CONVERSATION" not in prompt
    h.history.assert_not_called()


def test_briefing_reminder_gets_the_full_context_prompt():
    reminder = _reminder(description="Daily briefing", briefing="true")
    with harness([]) as h:
        h.knowledge.return_value = ("- groceries: milk", "")
        h.profile.return_value = {"name": "Sam"}
        _generate_message(reminder, "+15551234567", "sms")

    prompt = h.converse.call_args[0][0]
    assert "USER'S SAVED LISTS" in prompt
    assert "focus on today" in prompt


# --- context prompt ---

@patch(f"{MODULE}._load_today_focus", return_value="")
@patch(f"{MODULE}._load_user_knowledge")
@patch(f"{MODULE}.get_conversation_history")
@patch(f"{MODULE}.get_user_profile")
def test_build_context_prompt_includes_profile(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = {"name": "Sam", "goals": "Lose 10 lbs"}
    mock_history.return_value = []
    mock_lists.return_value = ("", "")

    prompt = _build_context_prompt(_reminder(), "+15551234567", "sms")

    assert "Sam" in prompt
    assert "Lose 10 lbs" in prompt


@patch(f"{MODULE}._load_today_focus", return_value="")
@patch(f"{MODULE}._load_user_knowledge")
@patch(f"{MODULE}.get_conversation_history")
@patch(f"{MODULE}.get_user_profile")
def test_build_context_prompt_includes_lists(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = None
    mock_history.return_value = []
    mock_lists.return_value = ("- groceries: milk, eggs, bread", "")

    prompt = _build_context_prompt(_reminder(), "+15551234567", "sms")

    assert "groceries" in prompt
    assert "milk, eggs, bread" in prompt


@patch(f"{MODULE}._load_today_focus", return_value="")
@patch(f"{MODULE}._load_user_knowledge")
@patch(f"{MODULE}.get_conversation_history")
@patch(f"{MODULE}.get_user_profile")
def test_build_context_prompt_includes_history(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = None
    mock_history.return_value = [
        {"role": "user", "content": [{"text": "What should I eat today?"}]},
        {"role": "assistant", "content": [{"text": "Try grilled chicken and veggies."}]},
    ]
    mock_lists.return_value = ("", "")

    prompt = _build_context_prompt(_reminder(), "+15551234567", "sms")

    assert "What should I eat today?" in prompt
    assert "grilled chicken" in prompt


# --- nagging: "remind me until I dismiss it" ---

def _nagging(phone="+15551234567", **attrs):
    """A due reminder that repeats until the user dismisses it."""
    fields = {
        "schedule_kind": "once",
        "briefing": "false",
        "nag": "true",
        "nag_interval_minutes": 5,
        "nag_max": 3,
        "nag_count": 0,
        "awaiting_dismissal": "false",
        "next_fire_at": NOW.isoformat(),
    }
    fields.update(attrs)
    return _reminder(phone=phone, **fields)


def test_first_nag_send_claims_the_follow_up_slot():
    with harness([_nagging()]) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1
        # The first send is still written by Claude.
        h.converse.assert_called_once()

    state = h.claim.call_args[0][3]
    assert parse_utc(state["next_fire_at"]) == NOW + timedelta(minutes=5)
    assert state["nag_count"] == 1
    assert state["awaiting_dismissal"] == "true"
    assert state["active"] == "true"


def test_follow_up_uses_fixed_text_and_makes_no_claude_call():
    follow_up = _nagging(nag_count=1, awaiting_dismissal="true")
    with harness([follow_up]) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1

    h.converse.assert_not_called()
    h.sms.assert_called_once_with("+15551234567", 'Still on: Drink water\nReply "done" to stop.')
    state = h.claim.call_args[0][3]
    assert state["nag_count"] == 2
    assert state["awaiting_dismissal"] == "true"


def test_telegram_follow_up_text_carries_the_emoji_and_no_reply_hint():
    follow_up = _nagging(phone="tg:987654321", nag_count=1, awaiting_dismissal="true")
    with harness([follow_up]) as h:
        lambda_handler({}, None)

    text = h.telegram.call_args[0][1]
    assert text == "⏰ Still on: Drink water"
    assert "Reply" not in text


def test_capped_last_send_deactivates_a_one_off():
    last = _nagging(nag_count=3, awaiting_dismissal="true")
    with harness([last]) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1

    h.converse.assert_not_called()
    h.sms.assert_called_once_with(
        "+15551234567", "Last call: Drink water. I'll stop reminding you now."
    )
    state = h.claim.call_args[0][3]
    assert state["active"] == "false"
    assert state["nag_count"] == 0
    assert state["awaiting_dismissal"] == "false"


def test_capped_last_send_reschedules_a_daily():
    last = _nagging(
        schedule_kind="daily", time_of_day="12:00", nag_count=3, awaiting_dismissal="true"
    )
    with harness([last]) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1

    state = h.claim.call_args[0][3]
    assert "active" not in state
    assert parse_utc(state["next_fire_at"]) == _eastern(2026, 9, 20, 12, 0)
    assert state["nag_count"] == 0
    assert state["awaiting_dismissal"] == "false"


def test_last_call_on_telegram_uses_the_emoji_wording():
    last = _nagging(phone="tg:987654321", nag_count=3, awaiting_dismissal="true")
    with harness([last]) as h:
        lambda_handler({}, None)

    assert h.telegram.call_args[0][1] == (
        "⏰ Last call: Drink water. I'll stop reminding you now."
    )


def test_a_failed_nag_send_does_not_use_up_a_follow_up():
    follow_up = _nagging(nag_count=1, awaiting_dismissal="true")
    with harness([follow_up]) as h:
        h.sms.side_effect = RuntimeError("telco down")
        lambda_handler({}, None)

    kwargs = h.update.call_args[1]
    assert kwargs["nag_count"] == 1
    assert kwargs["awaiting_dismissal"] == "true"
    assert kwargs["next_fire_at"] == NOW.isoformat()


def test_nagging_fires_during_quiet_hours():
    # The user chose the time, and the cap bounds the noise.
    night = _eastern(2026, 9, 19, 3, 0).astimezone(timezone.utc)
    due = _nagging(next_fire_at=night.isoformat())
    with harness([due], now=night) as h:
        assert lambda_handler({}, None)["remindersSent"] == 1


def test_nag_on_an_interval_reminder_is_ignored():
    # Interval reminders already repeat, so the flag must not change anything.
    due = _reminder(
        schedule_kind="interval", interval_hours=6, briefing="false", nag="true",
        next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        lambda_handler({}, None)

    h.converse.assert_called_once()
    state = h.claim.call_args[0][3]
    assert "nag_count" not in state
    assert parse_utc(state["next_fire_at"]) == NOW + timedelta(hours=6)


def test_a_plain_reminder_keeps_its_old_behaviour():
    due = _reminder(
        schedule_kind="once", remind_at="2026-09-19T12:00", briefing="false",
        next_fire_at=NOW.isoformat(),
    )
    with harness([due]) as h:
        lambda_handler({}, None)

    h.converse.assert_called_once()
    state = h.claim.call_args[0][3]
    assert state["active"] == "false"
    assert "awaiting_dismissal" not in state


# --- Telegram buttons ---

def _buttons_of(harness_obj):
    return harness_obj.telegram.call_args[0][2]


def test_nag_reminders_get_done_and_snooze_on_every_send():
    for count, awaiting in ((0, "false"), (1, "true"), (3, "true")):
        due = _nagging(phone="tg:987654321", nag_count=count, awaiting_dismissal=awaiting)
        with harness([due]) as h:
            lambda_handler({}, None)

        assert _buttons_of(h) == [
            [("✅ Done", "rd:abc12345"), ("\U0001F4A4 Snooze 10 min", "rs:abc12345:10")]
        ]


def test_plain_one_off_and_daily_get_a_snooze_button():
    for attrs in ({"schedule_kind": "once"}, {"schedule_kind": "daily", "time_of_day": "12:00"}):
        due = _reminder(
            phone="tg:987654321", briefing="false", next_fire_at=NOW.isoformat(), **attrs
        )
        with harness([due]) as h:
            lambda_handler({}, None)

        assert _buttons_of(h) == [[("\U0001F4A4 Snooze 10 min", "rs:abc12345:10")]]


def test_interval_reminders_and_briefings_get_no_buttons():
    interval = _reminder(
        phone="tg:987654321", schedule_kind="interval", interval_hours=6,
        briefing="false", next_fire_at=NOW.isoformat(),
    )
    briefing = _reminder(
        phone="tg:987654321", schedule_kind="daily", time_of_day="12:00",
        briefing="true", next_fire_at=NOW.isoformat(),
    )
    for due in (interval, briefing):
        with harness([due]) as h:
            lambda_handler({}, None)
        assert _buttons_of(h) is None


def test_callback_data_stays_inside_telegrams_64_byte_limit():
    due = _nagging(phone="tg:987654321")
    with harness([due]) as h:
        lambda_handler({}, None)

    for label, data in _buttons_of(h)[0]:
        assert len(data.encode("utf-8")) <= 64


def test_the_text_channel_gets_no_buttons():
    due = _nagging()
    with harness([due]) as h:
        lambda_handler({}, None)

    # send_sms takes the number and the text, and nothing else.
    assert h.sms.call_args[0] == ("+15551234567", "Time to drink some water!")
    h.telegram.assert_not_called()
