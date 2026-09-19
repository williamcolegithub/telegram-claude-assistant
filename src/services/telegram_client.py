import os
import logging

import requests

from utils.telegram_format import markdown_to_telegram_html, split_message

logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


def send_telegram_message(chat_id, text):
    """Send a message via the Telegram Bot API.

    Long text is split into chunks and sent in order. Each chunk is converted
    to Telegram's HTML subset; if Telegram rejects the formatting with a 400,
    the chunk is resent as plain, unconverted text.

    Args:
        chat_id: Telegram chat ID (numeric string).
        text: Message content to send.

    Raises:
        Exception: If a chunk cannot be delivered, even as plain text.
    """
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN not configured — cannot send message")
        return

    if not text or not text.strip():
        logger.warning("Refusing to send empty Telegram message to chat_id=%s", chat_id)
        return

    for chunk in split_message(text):
        _send_chunk(chat_id, chunk)


def _send_chunk(chat_id, chunk):
    """Send one chunk as HTML, falling back to plain text on a 400."""
    html = markdown_to_telegram_html(chunk)

    if _post(chat_id, html, parse_mode="HTML"):
        logger.info("Telegram message sent to chat_id=%s", chat_id)
        return

    logger.warning(
        "Telegram rejected HTML formatting for chat_id=%s — resending as plain text",
        chat_id,
    )
    if not _post(chat_id, chunk):
        logger.error("Telegram rejected plain text for chat_id=%s", chat_id)
        raise RuntimeError(f"Telegram rejected message for chat_id={chat_id}")

    logger.info("Telegram plain-text message sent to chat_id=%s", chat_id)


def _post(chat_id, text, parse_mode=None):
    """POST one sendMessage call.

    Returns:
        True if Telegram accepted it, False if Telegram answered 400.

    Raises:
        RuntimeError: On any other transport or API failure.
    """
    url = f"{BASE_URL}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        response = requests.post(url, json=payload, timeout=10)
    except requests.RequestException as e:
        # requests puts the full URL — bot token included — in its error text,
        # so log and raise the error type only. Never the message or traceback.
        error_name = type(e).__name__
        logger.error("Telegram request failed for chat_id=%s: %s", chat_id, error_name)
        raise RuntimeError(f"Telegram request failed: {error_name}") from None

    if response.status_code == 400:
        return False
    if response.status_code >= 400:
        logger.error("Telegram answered %s for chat_id=%s", response.status_code, chat_id)
        raise RuntimeError(f"Telegram answered {response.status_code}")
    return True
