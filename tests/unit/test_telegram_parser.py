import json

from utils.telegram_parser import parse_telegram_webhook


def test_parse_telegram_webhook_string_body():
    event = {
        "body": json.dumps({
            "update_id": 123456789,
            "message": {
                "message_id": 42,
                "from": {"id": 987654321, "first_name": "Sam"},
                "chat": {"id": 987654321, "type": "private"},
                "date": 1708790400,
                "text": "Hello bot!",
            },
        })
    }

    result = parse_telegram_webhook(event)

    assert result["user_id"] == "tg:987654321"
    assert result["chat_id"] == "987654321"
    assert result["message_text"] == "Hello bot!"


def test_parse_telegram_webhook_dict_body():
    event = {
        "body": {
            "update_id": 123456789,
            "message": {
                "message_id": 42,
                "from": {"id": 111222333, "first_name": "Test"},
                "chat": {"id": 111222333, "type": "private"},
                "date": 1708790400,
                "text": "Hi there",
            },
        }
    }

    result = parse_telegram_webhook(event)

    assert result["user_id"] == "tg:111222333"
    assert result["chat_id"] == "111222333"
    assert result["message_text"] == "Hi there"


def test_parse_telegram_webhook_ignores_headers():
    """Headers (including the secret token) are not part of the parsed message."""
    event = {
        "headers": {"x-telegram-bot-api-secret-token": "test-webhook-secret"},
        "body": json.dumps({
            "update_id": 123456789,
            "message": {
                "message_id": 42,
                "from": {"id": 987654321, "first_name": "Sam"},
                "chat": {"id": 987654321, "type": "private"},
                "date": 1708790400,
                "text": "Hello bot!",
            },
        }),
    }

    result = parse_telegram_webhook(event)

    assert result == {
        "user_id": "tg:987654321",
        "chat_id": "987654321",
        "message_text": "Hello bot!",
    }


def test_parse_telegram_webhook_no_text():
    """Non-text updates (e.g., photo) should return empty text."""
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

    result = parse_telegram_webhook(event)

    assert result["user_id"] == "tg:987654321"
    assert result["message_text"] == ""


# --- button presses ---

def _callback_event(data="rd:abc12345", chat_id=987654321, message_id=42):
    return {
        "body": json.dumps({
            "update_id": 123456790,
            "callback_query": {
                "id": "4382bfdwdsb323b2d9",
                "from": {"id": chat_id, "first_name": "Sam"},
                "message": {
                    "message_id": message_id,
                    "chat": {"id": chat_id, "type": "private"},
                    "text": "⏰ Still on: Take meds",
                },
                "data": data,
            },
        })
    }


def test_parse_callback_query():
    result = parse_telegram_webhook(_callback_event())

    assert result["user_id"] == "tg:987654321"
    assert result["chat_id"] == "987654321"
    assert result["callback_id"] == "4382bfdwdsb323b2d9"
    assert result["callback_data"] == "rd:abc12345"
    assert result["message_id"] == 42
    # A button press carries no message text of its own.
    assert result["message_text"] == ""


def test_parse_callback_query_with_snooze_data():
    result = parse_telegram_webhook(_callback_event(data="rs:abc12345:10"))
    assert result["callback_data"] == "rs:abc12345:10"


def test_parse_callback_query_missing_fields():
    """A malformed callback must parse, not explode — the handler decides."""
    event = {"body": json.dumps({"callback_query": {"id": "cb-1"}})}

    result = parse_telegram_webhook(event)

    assert result["callback_id"] == "cb-1"
    assert result["callback_data"] == ""
    assert result["chat_id"] == ""
    assert result["message_id"] is None


def test_an_ordinary_message_carries_no_callback_fields():
    """The handler tells the two update types apart by the callback_id."""
    event = {"body": json.dumps({"message": {"chat": {"id": 1}, "text": "hi"}})}
    assert "callback_id" not in parse_telegram_webhook(event)
