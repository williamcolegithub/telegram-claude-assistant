from unittest.mock import patch, MagicMock

import pytest
import requests

from services.telegram_client import (
    answer_callback_query,
    remove_buttons,
    send_telegram_message,
)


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


# --- inline keyboard buttons ---

BUTTONS = [[("✅ Done", "rd:abc12345"), ("\U0001F4A4 Snooze 10 min", "rs:abc12345:10")]]

EXPECTED_KEYBOARD = [
    [
        {"text": "✅ Done", "callback_data": "rd:abc12345"},
        {"text": "\U0001F4A4 Snooze 10 min", "callback_data": "rs:abc12345:10"},
    ]
]


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_buttons_become_an_inline_keyboard(mock_post):
    mock_post.return_value = _ok_response()

    send_telegram_message("987654321", "Still on: meds", buttons=BUTTONS)

    sent = mock_post.call_args[1]["json"]
    assert sent["reply_markup"] == {"inline_keyboard": EXPECTED_KEYBOARD}


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_two_argument_calls_send_no_reply_markup(mock_post):
    mock_post.return_value = _ok_response()

    send_telegram_message("987654321", "Hello")

    assert "reply_markup" not in mock_post.call_args[1]["json"]


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_buttons_are_attached_to_the_last_chunk_only(mock_post):
    mock_post.return_value = _ok_response()

    send_telegram_message("987654321", "a" * 3000 + "\n\n" + "b" * 1000, buttons=BUTTONS)

    assert mock_post.call_count == 2
    first, second = mock_post.call_args_list
    assert "reply_markup" not in first[1]["json"]
    assert second[1]["json"]["reply_markup"] == {"inline_keyboard": EXPECTED_KEYBOARD}


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_plain_text_fallback_keeps_the_buttons(mock_post):
    mock_post.side_effect = [_bad_request_response(), _ok_response()]

    send_telegram_message("987654321", "**bold** text", buttons=BUTTONS)

    retry = mock_post.call_args_list[1][1]["json"]
    assert retry["text"] == "**bold** text"
    assert retry["reply_markup"] == {"inline_keyboard": EXPECTED_KEYBOARD}


# --- answering and clearing button presses ---

@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_answer_callback_query_posts_the_toast(mock_post):
    mock_post.return_value = _ok_response()

    answer_callback_query("cb-1", "Done ✅")

    url, = mock_post.call_args[0]
    assert "/answerCallbackQuery" in url
    assert mock_post.call_args[1]["json"] == {
        "callback_query_id": "cb-1",
        "text": "Done ✅",
    }


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_remove_buttons_clears_the_keyboard(mock_post):
    mock_post.return_value = _ok_response()

    remove_buttons("987654321", 42)

    url, = mock_post.call_args[0]
    assert "/editMessageReplyMarkup" in url
    assert mock_post.call_args[1]["json"] == {
        "chat_id": "987654321",
        "message_id": 42,
        "reply_markup": {"inline_keyboard": []},
    }


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_cosmetic_calls_swallow_failures(mock_post):
    """Neither call matters enough to break the handler that made it."""
    mock_post.side_effect = requests.ConnectionError("boom")
    answer_callback_query("cb-1", "Done")
    remove_buttons("987654321", 42)

    response = _ok_response()
    response.status_code = 500
    mock_post.side_effect = None
    mock_post.return_value = response
    answer_callback_query("cb-1", "Done")
    remove_buttons("987654321", 42)

    mock_post.return_value = _bad_request_response()
    answer_callback_query("cb-1", "Done")
    remove_buttons("987654321", 42)


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "test-token-123")
@patch("services.telegram_client.requests.post")
def test_cosmetic_call_failure_never_leaks_the_bot_token(mock_post, caplog):
    mock_post.side_effect = requests.ConnectionError(
        "Max retries exceeded with url: /bottest-token-123/answerCallbackQuery"
    )

    answer_callback_query("cb-1", "Done")
    remove_buttons("987654321", 42)

    assert "test-token-123" not in caplog.text


@patch("services.telegram_client.TELEGRAM_BOT_TOKEN", "")
@patch("services.telegram_client.requests.post")
def test_cosmetic_calls_need_a_token(mock_post):
    answer_callback_query("cb-1", "Done")
    remove_buttons("987654321", 42)
    mock_post.assert_not_called()
