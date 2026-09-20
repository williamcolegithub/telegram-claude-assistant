import json
import logging

logger = logging.getLogger(__name__)


def parse_telegram_webhook(event):
    """Extract message fields from a Telegram Bot API webhook event via API Gateway.

    Returns dict with: user_id, chat_id, message_text. A button press
    (callback_query) adds callback_id, callback_data, and message_id, which is
    how the handler tells the two update types apart.
    """
    body = event.get("body", "{}")
    if isinstance(body, str):
        body = json.loads(body)

    callback = body.get("callback_query")
    if callback:
        return _parse_callback_query(callback)

    message = body.get("message", {})
    chat = message.get("chat", {})
    chat_id = str(chat.get("id", ""))
    text = message.get("text", "")

    return {
        "user_id": f"tg:{chat_id}",
        "chat_id": chat_id,
        "message_text": text,
    }


def _parse_callback_query(callback):
    """Pull the fields a button press carries: who pressed it, and on which message."""
    message = callback.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))

    return {
        "user_id": f"tg:{chat_id}",
        "chat_id": chat_id,
        "message_text": "",
        "callback_id": str(callback.get("id", "")),
        "callback_data": callback.get("data", "") or "",
        "message_id": message.get("message_id"),
    }
