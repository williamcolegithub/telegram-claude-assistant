import json
from unittest.mock import patch, MagicMock

from handlers.inbound_telegram import lambda_handler


def _make_telegram_event(chat_id=987654321, text="Hello"):
    return {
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
        "body": json.dumps({
            "update_id": 123456789,
            "message": {
                "message_id": 43,
                "from": {"id": 987654321, "first_name": "Sam"},
                "chat": {"id": 987654321, "type": "private"},
                "date": 1708790400,
                "photo": [{"file_id": "abc"}],
            },
        })
    }

    result = lambda_handler(event, None)

    assert result["statusCode"] == 200
    mock_save.assert_not_called()
    mock_telegram.assert_not_called()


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
    result = lambda_handler(event, None)

    assert result["statusCode"] == 200
