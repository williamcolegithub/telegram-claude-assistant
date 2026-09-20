import json
import os
from unittest.mock import patch, MagicMock

import pytest

from handlers.inbound_telegram import lambda_handler

SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def no_pending_reminders():
    """Keep the pending-reminder lookup off DynamoDB in every test here."""
    with patch(
        "handlers.inbound_telegram.pending_dismissal_reminders", return_value=[]
    ) as mock:
        yield mock


def _make_telegram_event(
    chat_id=987654321, text="Hello", secret=SECRET, header_name=None
):
    event = {
        "body": json.dumps({
            "update_id": 123456789,
            "message": {
                "message_id": 42,
                "from": {"id": chat_id, "first_name": "Sam"},
                "chat": {"id": chat_id, "type": "private"},
                "date": 1708790400,
                "text": text,
            },
        })
    }
    if secret is not None:
        name = header_name or "x-telegram-bot-api-secret-token"
        event["headers"] = {name: secret}
    return event


def _with_secret(**extra):
    """Environment with the webhook secret configured."""
    env = {"TELEGRAM_WEBHOOK_SECRET": SECRET, "TELEGRAM_ALLOWED_CHAT_IDS": ""}
    env.update(extra)
    return patch.dict(os.environ, env, clear=False)


# --- Happy path ---


@patch("handlers.inbound_telegram.send_telegram_message")
@patch(
    "handlers.inbound_telegram.converse",
    return_value="Hey! I can help with that.",
)
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch(
    "handlers.inbound_telegram.get_conversation_history",
    return_value=[{"role": "user", "content": [{"text": "Hello"}]}],
)
@patch("handlers.inbound_telegram.save_message")
def test_handler_full_flow(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(chat_id=111222333, text="Hello")
    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200

    # Should save user message and assistant reply
    assert mock_save.call_count == 2
    mock_save.assert_any_call("tg:111222333", "user", "Hello")
    mock_save.assert_any_call(
        "tg:111222333", "assistant", "Hey! I can help with that."
    )

    # Should send Telegram reply
    mock_telegram.assert_called_once_with("111222333", "Hey! I can help with that.")

    # Should call Bedrock with telegram channel and user_id
    mock_converse.assert_called_once()
    call_kwargs = mock_converse.call_args
    assert call_kwargs[1]["user_id"] == "tg:111222333"


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.save_message")
def test_handler_ignores_non_text(mock_save, mock_telegram):
    event = {
        "headers": {"x-telegram-bot-api-secret-token": SECRET},
        "body": json.dumps({
            "update_id": 123456789,
            "message": {
                "message_id": 43,
                "from": {"id": 987654321, "first_name": "Sam"},
                "chat": {"id": 987654321, "type": "private"},
                "date": 1708790400,
                "photo": [{"file_id": "abc"}],
            },
        }),
    }

    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_save.assert_not_called()
    mock_telegram.assert_not_called()


def test_handler_accepts_sample_event():
    """The checked-in sample event carries the secret header."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "events", "telegram_webhook.json")) as handle:
        event = json.load(handle)

    with _with_secret():
        with patch("handlers.inbound_telegram.save_message"), patch(
            "handlers.inbound_telegram.get_conversation_history", return_value=[]
        ), patch(
            "handlers.inbound_telegram.get_user_profile", return_value=None
        ), patch(
            "handlers.inbound_telegram.converse", return_value="Sure!"
        ), patch(
            "handlers.inbound_telegram.send_telegram_message"
        ) as mock_telegram:
            result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_telegram.assert_called_once()


# --- Secret token check ---


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
def test_rejects_missing_secret_header(mock_save, mock_converse, mock_telegram):
    event = _make_telegram_event(secret=None)

    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 403
    mock_save.assert_not_called()
    mock_converse.assert_not_called()
    mock_telegram.assert_not_called()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
def test_rejects_wrong_secret_header(mock_save, mock_converse, mock_telegram):
    event = _make_telegram_event(secret="not-the-secret")

    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 403
    mock_save.assert_not_called()
    mock_converse.assert_not_called()
    mock_telegram.assert_not_called()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
def test_rejects_non_ascii_secret_header_without_crashing(
    mock_save, mock_converse, mock_telegram
):
    event = _make_telegram_event(secret="sécret-✓")

    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 403
    mock_save.assert_not_called()
    mock_converse.assert_not_called()
    mock_telegram.assert_not_called()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
def test_rejects_when_secret_not_configured(mock_save, mock_converse, mock_telegram):
    """Fail closed: no configured secret means nobody gets through."""
    event = _make_telegram_event()

    with patch.dict(os.environ, {"TELEGRAM_WEBHOOK_SECRET": ""}, clear=False):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 403
    mock_save.assert_not_called()
    mock_converse.assert_not_called()
    mock_telegram.assert_not_called()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", return_value="Hi")
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_secret_header_lookup_is_case_insensitive(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(header_name="X-Telegram-Bot-Api-Secret-Token")

    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_telegram.assert_called_once()


# --- Allow list ---


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
def test_blocked_chat_is_ignored(mock_save, mock_converse, mock_telegram):
    event = _make_telegram_event(chat_id=555)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS="111222333,444555666"):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_save.assert_not_called()
    mock_converse.assert_not_called()
    mock_telegram.assert_not_called()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", return_value="Hi")
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_allowed_chat_is_processed(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(chat_id=111222333)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS=" 111222333 , 444555666 "):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_telegram.assert_called_once()


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", return_value="Hi")
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_empty_allow_list_allows_every_chat(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(chat_id=999888777)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS=""):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_telegram.assert_called_once()


# --- Failure handling ---


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", side_effect=Exception("Bedrock error"))
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch(
    "handlers.inbound_telegram.get_conversation_history",
    return_value=[{"role": "user", "content": [{"text": "Hello"}]}],
)
@patch("handlers.inbound_telegram.save_message")
def test_handler_returns_200_on_error(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    """Handler should always return 200 to prevent Telegram retries."""
    event = _make_telegram_event()
    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", side_effect=Exception("Bedrock error"))
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_apology_sent_when_handler_fails(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(chat_id=111222333)
    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_telegram.assert_called_once()
    chat_id, apology = mock_telegram.call_args[0]
    assert chat_id == "111222333"
    assert "went wrong" in apology


@patch(
    "handlers.inbound_telegram.send_telegram_message",
    side_effect=Exception("Telegram down"),
)
@patch("handlers.inbound_telegram.converse", side_effect=Exception("Bedrock error"))
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_failing_apology_does_not_raise(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event()
    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", return_value="   ")
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_empty_reply_uses_fallback(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram
):
    event = _make_telegram_event(chat_id=111222333)
    with _with_secret():
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200

    sent_chat_id, sent_text = mock_telegram.call_args[0]
    assert sent_text.strip()
    # The fallback is saved as the assistant message, not an empty string
    mock_save.assert_any_call("tg:111222333", "assistant", sent_text)


# --- Pending reminders reach the prompt ---


@patch("handlers.inbound_telegram.send_telegram_message")
@patch("handlers.inbound_telegram.converse", return_value="Hi")
@patch("handlers.inbound_telegram.get_user_profile", return_value=None)
@patch("handlers.inbound_telegram.get_conversation_history", return_value=[])
@patch("handlers.inbound_telegram.save_message")
def test_pending_reminders_are_passed_to_the_prompt(
    mock_save, mock_history, mock_profile, mock_converse, mock_telegram,
    no_pending_reminders,
):
    no_pending_reminders.return_value = [
        {"reminder_id": "abc12345", "description": "Take meds"}
    ]
    event = _make_telegram_event(chat_id=111222333)

    with _with_secret():
        lambda_handler(event, None)

    no_pending_reminders.assert_called_once_with("tg:111222333")
    system_prompt = mock_converse.call_args[0][0]
    assert "REMINDERS AWAITING DISMISSAL:" in system_prompt
    assert "Take meds" in system_prompt


# --- Button presses ---


def _callback_event(data="rd:abc12345", chat_id=987654321, secret=SECRET, message_id=42):
    event = {
        "body": json.dumps({
            "update_id": 123456790,
            "callback_query": {
                "id": "cb-1",
                "from": {"id": chat_id, "first_name": "Sam"},
                "message": {
                    "message_id": message_id,
                    "chat": {"id": chat_id, "type": "private"},
                },
                "data": data,
            },
        })
    }
    if secret is not None:
        event["headers"] = {"x-telegram-bot-api-secret-token": secret}
    return event


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.dismiss_reminder")
def test_done_button_dismisses_and_reports_back(
    mock_dismiss, mock_save, mock_converse, mock_answer, mock_remove
):
    mock_dismiss.return_value = {
        "status": "dismissed",
        "count": 1,
        "dismissed": [{"reminder_id": "abc12345", "description": "Take meds"}],
    }
    event = _callback_event(chat_id=111222333)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS="111222333"):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_dismiss.assert_called_once_with("tg:111222333", "abc12345")
    mock_answer.assert_called_once_with("cb-1", "Done ✅")
    mock_remove.assert_called_once_with("111222333", 42)
    mock_save.assert_called_once_with(
        "tg:111222333", "assistant", "✅ Marked done: Take meds"
    )
    # A button press never costs a model call.
    mock_converse.assert_not_called()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.snooze_reminder")
def test_snooze_button_snoozes_and_reports_back(
    mock_snooze, mock_save, mock_converse, mock_answer, mock_remove
):
    mock_snooze.return_value = {
        "status": "snoozed",
        "minutes": 10,
        "count": 1,
        "snoozed": [{"reminder_id": "abc12345", "description": "Take meds"}],
    }
    event = _callback_event(data="rs:abc12345:10", chat_id=111222333)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS="111222333"):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_snooze.assert_called_once_with("tg:111222333", "abc12345", 10)
    mock_answer.assert_called_once_with("cb-1", "Snoozed 10 min \U0001F4A4")
    mock_save.assert_called_once_with(
        "tg:111222333", "assistant", "\U0001F4A4 Snoozed 10 min: Take meds"
    )
    mock_converse.assert_not_called()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.dismiss_reminder")
def test_unknown_reminder_gets_the_stale_toast(
    mock_dismiss, mock_save, mock_answer, mock_remove
):
    mock_dismiss.return_value = {"error": "No reminder with id 'abc12345'."}

    with _with_secret():
        result = lambda_handler(_callback_event(), None)

    assert result["statusCode"] == 200
    mock_answer.assert_called_once_with("cb-1", "That reminder is no longer active")
    mock_save.assert_not_called()
    # The keyboard still comes off the stale message.
    mock_remove.assert_called_once()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.snooze_reminder")
@patch("handlers.inbound_telegram.dismiss_reminder")
@pytest.mark.parametrize(
    "data", ["", "nonsense", "rd", "rd:", "rd:a:b", "rs:abc12345", "xx:abc12345"]
)
def test_malformed_callback_data_never_raises(
    mock_dismiss, mock_snooze, mock_save, mock_answer, mock_remove, data
):
    with _with_secret():
        result = lambda_handler(_callback_event(data=data), None)

    assert result["statusCode"] == 200
    mock_answer.assert_called_once_with("cb-1", "That reminder is no longer active")
    mock_save.assert_not_called()
    if data != "rd:":
        mock_dismiss.assert_not_called()
    mock_snooze.assert_not_called()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.dismiss_reminder", side_effect=RuntimeError("dynamo"))
def test_a_failing_dismiss_still_answers_the_button(
    mock_dismiss, mock_save, mock_answer, mock_remove
):
    with _with_secret():
        result = lambda_handler(_callback_event(), None)

    assert result["statusCode"] == 200
    mock_answer.assert_called_once_with("cb-1", "That reminder is no longer active")


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.converse")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.dismiss_reminder")
def test_button_press_from_a_blocked_chat_is_ignored(
    mock_dismiss, mock_save, mock_converse, mock_answer, mock_remove
):
    """The allow list covers button presses too."""
    event = _callback_event(chat_id=555)

    with _with_secret(TELEGRAM_ALLOWED_CHAT_IDS="111222333"):
        result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_dismiss.assert_not_called()
    mock_answer.assert_not_called()
    mock_remove.assert_not_called()
    mock_save.assert_not_called()
    mock_converse.assert_not_called()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.save_message")
@patch("handlers.inbound_telegram.dismiss_reminder")
def test_button_press_without_the_secret_header_is_rejected(
    mock_dismiss, mock_save, mock_answer, mock_remove
):
    """The secret check runs before anything else, button presses included."""
    with _with_secret():
        result = lambda_handler(_callback_event(secret=None), None)

    assert result["statusCode"] == 403
    mock_dismiss.assert_not_called()
    mock_answer.assert_not_called()
    mock_save.assert_not_called()


@patch("handlers.inbound_telegram.remove_buttons")
@patch("handlers.inbound_telegram.answer_callback_query")
@patch("handlers.inbound_telegram.save_message", side_effect=RuntimeError("dynamo"))
@patch("handlers.inbound_telegram.dismiss_reminder")
def test_a_failing_history_write_does_not_break_the_button(
    mock_dismiss, mock_save, mock_answer, mock_remove
):
    mock_dismiss.return_value = {
        "status": "dismissed",
        "count": 1,
        "dismissed": [{"reminder_id": "abc12345", "description": "Take meds"}],
    }

    with _with_secret():
        result = lambda_handler(_callback_event(), None)

    assert result["statusCode"] == 200
    mock_answer.assert_called_once_with("cb-1", "Done ✅")
