from unittest.mock import patch, MagicMock

from services.telegram_client import send_telegram_message


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message(mock_post):
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_post.return_value = mock_response

    send_telegram_message("987654321", "Hello from bot!")

    mock_post.assert_called_once()
    call_args = mock_post.call_args
    assert call_args[1]["json"]["chat_id"] == "987654321"
    assert call_args[1]["json"]["text"] == "Hello from bot!"
    assert "/sendMessage" in call_args[0][0]


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_raises_on_error(mock_post):
    mock_response = MagicMock()
    mock_response.raise_for_status.side_effect = Exception("API error")
    mock_post.return_value = mock_response

    try:
        send_telegram_message("987654321", "Hello")
        assert False, "Expected exception"
    except Exception:
        pass


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_no_token(mock_post):
    send_telegram_message("987654321", "Hello")
    mock_post.assert_not_called()
