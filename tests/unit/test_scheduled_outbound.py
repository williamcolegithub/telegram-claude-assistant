from unittest.mock import patch, MagicMock
from datetime import datetime, timezone, timedelta

from handlers.scheduled_outbound import lambda_handler, _is_due, _build_context_prompt


def _make_reminder(phone="+15551234567", last_sent=None, interval_hours=1):
    reminder = {
        "phone_number": phone,
        "data_type": "reminder",
        "active": "true",
        "description": "Drink water",
    }
    if last_sent:
        reminder["last_sent"] = last_sent
    if interval_hours != 1:
        reminder["interval_hours"] = str(interval_hours)
    return reminder


def test_is_due_no_last_sent():
    reminder = _make_reminder()
    assert _is_due(reminder, datetime.now(timezone.utc)) is True


def test_is_due_recently_sent():
    now = datetime.now(timezone.utc)
    reminder = _make_reminder(last_sent=(now - timedelta(minutes=30)).isoformat())
    assert _is_due(reminder, now) is False


def test_is_due_enough_time_passed():
    now = datetime.now(timezone.utc)
    reminder = _make_reminder(last_sent=(now - timedelta(hours=2)).isoformat())
    assert _is_due(reminder, now) is True


def test_is_due_custom_interval():
    now = datetime.now(timezone.utc)
    reminder = _make_reminder(
        last_sent=(now - timedelta(hours=5)).isoformat(), interval_hours=6
    )
    assert _is_due(reminder, now) is False


@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge", return_value=("", ""))
@patch("handlers.scheduled_outbound.get_conversation_history", return_value=[])
@patch("handlers.scheduled_outbound.get_user_profile", return_value=None)
@patch("handlers.scheduled_outbound.update_reminder_last_sent")
@patch("handlers.scheduled_outbound.save_message")
@patch("handlers.scheduled_outbound.send_sms")
@patch(
    "handlers.scheduled_outbound.converse",
    return_value="Time to drink some water!",
)
@patch("handlers.scheduled_outbound.get_active_reminders")
def test_handler_sends_due_reminders(
    mock_reminders, mock_converse, mock_sms, mock_save, mock_update,
    mock_profile, mock_history, mock_lists, mock_today,
):
    mock_reminders.return_value = [_make_reminder(phone="+15559999999")]

    result = lambda_handler({}, None)

    assert result["statusCode"] == 200
    assert result["remindersSent"] == 1
    mock_sms.assert_called_once_with("+15559999999", "Time to drink some water!")
    mock_save.assert_called_once()
    mock_update.assert_called_once()


@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge", return_value=("", ""))
@patch("handlers.scheduled_outbound.get_conversation_history", return_value=[])
@patch("handlers.scheduled_outbound.get_user_profile", return_value=None)
@patch("handlers.scheduled_outbound.update_reminder_last_sent")
@patch("handlers.scheduled_outbound.save_message")
@patch("handlers.scheduled_outbound.send_sms")
@patch("handlers.scheduled_outbound.converse")
@patch("handlers.scheduled_outbound.get_active_reminders")
def test_handler_skips_not_due(
    mock_reminders, mock_converse, mock_sms, mock_save, mock_update,
    mock_profile, mock_history, mock_lists, mock_today,
):
    now = datetime.now(timezone.utc)
    mock_reminders.return_value = [
        _make_reminder(last_sent=(now - timedelta(minutes=10)).isoformat())
    ]

    result = lambda_handler({}, None)

    assert result["remindersSent"] == 0
    mock_sms.assert_not_called()


@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge", return_value=("", ""))
@patch("handlers.scheduled_outbound.get_conversation_history", return_value=[])
@patch("handlers.scheduled_outbound.get_user_profile", return_value=None)
@patch("handlers.scheduled_outbound.update_reminder_last_sent")
@patch("handlers.scheduled_outbound.save_message")
@patch("handlers.scheduled_outbound.send_telegram_message")
@patch("handlers.scheduled_outbound.send_sms")
@patch(
    "handlers.scheduled_outbound.converse",
    return_value="Time to drink some water!",
)
@patch("handlers.scheduled_outbound.get_active_reminders")
def test_handler_routes_telegram_reminder(
    mock_reminders, mock_converse, mock_sms, mock_telegram, mock_save, mock_update,
    mock_profile, mock_history, mock_lists, mock_today,
):
    mock_reminders.return_value = [_make_reminder(phone="tg:987654321")]

    result = lambda_handler({}, None)

    assert result["statusCode"] == 200
    assert result["remindersSent"] == 1
    # Should use Telegram, not SMS
    mock_telegram.assert_called_once_with("987654321", "Time to drink some water!")
    mock_sms.assert_not_called()
    mock_save.assert_called_once_with(
        "tg:987654321", "assistant", "Time to drink some water!"
    )


# --- Context prompt tests ---

@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge")
@patch("handlers.scheduled_outbound.get_conversation_history")
@patch("handlers.scheduled_outbound.get_user_profile")
def test_build_context_prompt_includes_profile(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = {"name": "Sam", "goals": "Lose 10 lbs"}
    mock_history.return_value = []
    mock_lists.return_value = ("", "")

    reminder = _make_reminder()
    prompt = _build_context_prompt(reminder, "+15551234567", "sms")

    assert "Sam" in prompt
    assert "Lose 10 lbs" in prompt


@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge")
@patch("handlers.scheduled_outbound.get_conversation_history")
@patch("handlers.scheduled_outbound.get_user_profile")
def test_build_context_prompt_includes_lists(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = None
    mock_history.return_value = []
    mock_lists.return_value = ("- groceries: milk, eggs, bread", "")

    reminder = _make_reminder()
    prompt = _build_context_prompt(reminder, "+15551234567", "sms")

    assert "groceries" in prompt
    assert "milk, eggs, bread" in prompt


@patch("handlers.scheduled_outbound._load_today_focus", return_value="")
@patch("handlers.scheduled_outbound._load_user_knowledge")
@patch("handlers.scheduled_outbound.get_conversation_history")
@patch("handlers.scheduled_outbound.get_user_profile")
def test_build_context_prompt_includes_history(mock_profile, mock_history, mock_lists, mock_today):
    mock_profile.return_value = None
    mock_history.return_value = [
        {"role": "user", "content": [{"text": "What should I eat today?"}]},
        {"role": "assistant", "content": [{"text": "Try grilled chicken and veggies."}]},
    ]
    mock_lists.return_value = ("", "")

    reminder = _make_reminder()
    prompt = _build_context_prompt(reminder, "+15551234567", "sms")

    assert "What should I eat today?" in prompt
    assert "grilled chicken" in prompt
