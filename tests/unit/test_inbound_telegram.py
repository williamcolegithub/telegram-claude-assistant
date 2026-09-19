import json
import os
from unittest.mock import patch, MagicMock

from handlers.inbound_telegram import lambda_handler

SECRET = "test-webhook-secret"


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
