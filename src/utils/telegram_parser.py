import json
import logging

logger = logging.getLogger(__name__)


def parse_telegram_webhook(event):
    """Extract message fields from a Telegram Bot API webhook event via API Gateway.

    Returns dict with: user_id, chat_id, message_text
    """
    body = event.get("body", "{}")
    if isinstance(body, str):
        body = json.loads(body)

    message = body.get("message", {})
    chat = message.get("chat", {})
    chat_id = str(chat.get("id", ""))
    text = message.get("text", "")

    return {
        "user_id": f"tg:{chat_id}",
        "chat_id": chat_id,
        "message_text": text,
    }
