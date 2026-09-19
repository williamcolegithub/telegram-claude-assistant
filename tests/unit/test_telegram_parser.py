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
