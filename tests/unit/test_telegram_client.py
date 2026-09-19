from unittest.mock import patch, MagicMock

import pytest
import requests

from services.telegram_client import send_telegram_message


def _ok_response():
    response = MagicMock()
    response.status_code = 200
    response.raise_for_status = MagicMock()
    return response


def _bad_request_response():
    response = MagicMock()
    response.status_code = 400
    response.raise_for_status = MagicMock()
    return response


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message(mock_post):
    mock_post.return_value = _ok_response()

    send_telegram_message("987654321", "Hello from bot!")

    mock_post.assert_called_once()
    call_args = mock_post.call_args
    assert call_args[1]["json"]["chat_id"] == "987654321"
    assert call_args[1]["json"]["text"] == "Hello from bot!"
    assert call_args[1]["json"]["parse_mode"] == "HTML"
    assert "/sendMessage" in call_args[0][0]


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_converts_markdown(mock_post):
    mock_post.return_value = _ok_response()

    send_telegram_message("987654321", "**bold** and `code`")

    sent = mock_post.call_args[1]["json"]
    assert sent["text"] == "<b>bold</b> and <code>code</code>"
    assert sent["parse_mode"] == "HTML"


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_raises_on_error(mock_post):
    response = _ok_response()
    response.status_code = 500
    mock_post.return_value = response

    with pytest.raises(RuntimeError):
        send_telegram_message("987654321", "Hello")


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_transport_error_never_leaks_bot_token(mock_post, caplog):
    # requests includes the full URL (with the bot token) in its error text
    mock_post.side_effect = requests.ConnectionError(
        "Max retries exceeded with url: /bottest-token-123/sendMessage"
    )

    with pytest.raises(RuntimeError) as excinfo:
        send_telegram_message("987654321", "Hello")

    assert "test-token-123" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert "test-token-123" not in caplog.text


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_no_token(mock_post):
    send_telegram_message("987654321", "Hello")
    mock_post.assert_not_called()


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_send_telegram_message_skips_empty_text(mock_post):
    send_telegram_message("987654321", "   \n ")
    mock_post.assert_not_called()


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_400_falls_back_to_plain_text(mock_post):
    mock_post.side_effect = [_bad_request_response(), _ok_response()]

    send_telegram_message("987654321", "**bold** text")

    assert mock_post.call_count == 2
    first, second = mock_post.call_args_list
    assert first[1]["json"]["parse_mode"] == "HTML"
    # The retry sends the original, unconverted text with no parse_mode
    assert second[1]["json"]["text"] == "**bold** text"
    assert "parse_mode" not in second[1]["json"]


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_raises_when_plain_text_fallback_also_fails(mock_post):
    mock_post.side_effect = [_bad_request_response(), _bad_request_response()]

    with pytest.raises(Exception):
        send_telegram_message("987654321", "**bold** text")

    assert mock_post.call_count == 2


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_long_text_is_split_into_chunks(mock_post):
    mock_post.return_value = _ok_response()

    first = "a" * 3000
    second = "b" * 1000
    send_telegram_message("987654321", first + "\n\n" + second)

    assert mock_post.call_count == 2
    calls = mock_post.call_args_list
    assert calls[0][1]["json"]["text"] == first
    assert calls[1][1]["json"]["text"] == second
    assert all(len(call[1]["json"]["text"]) <= 4096 for call in calls)
