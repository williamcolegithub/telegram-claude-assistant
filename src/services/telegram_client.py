import os
import logging

import requests

from utils.telegram_format import markdown_to_telegram_html, split_message

logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


def send_telegram_message(chat_id, text, buttons=None):
    """Send a message via the Telegram Bot API.

    Long text is split into chunks and sent in order. Each chunk is converted
    to Telegram's HTML subset; if Telegram rejects the formatting with a 400,
    the chunk is resent as plain, unconverted text.

    Args:
        chat_id: Telegram chat ID (numeric string).
        text: Message content to send.
        buttons: Optional list of rows, each a list of (label, callback_data)
            pairs, shown as an inline keyboard under the last chunk.

    Raises:
        Exception: If a chunk cannot be delivered, even as plain text.
    """
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN not configured — cannot send message")
        return

    if not text or not text.strip():
        logger.warning("Refusing to send empty Telegram message to chat_id=%s", chat_id)
        return

    chunks = split_message(text)
    for index, chunk in enumerate(chunks):
        # Buttons belong under the end of the message, not in the middle of it.
        is_last = index == len(chunks) - 1
        _send_chunk(chat_id, chunk, buttons if is_last else None)


def answer_callback_query(callback_id, text=None):
    """Acknowledge a button press, optionally showing a short toast.

    Cosmetic: a failure is logged and swallowed, never raised.
    """
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text
    _post_quietly("answerCallbackQuery", payload, f"callback_id={callback_id}")


def remove_buttons(chat_id, message_id):
    """Strip the inline keyboard from a message the user has finished with.

    Cosmetic: a failure is logged and swallowed, never raised.
    """
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "reply_markup": {"inline_keyboard": []},
    }
    _post_quietly("editMessageReplyMarkup", payload, f"chat_id={chat_id}")


def _send_chunk(chat_id, chunk, buttons=None):
    """Send one chunk as HTML, falling back to plain text on a 400."""
    html = markdown_to_telegram_html(chunk)

    if _post("sendMessage", _message_payload(chat_id, html, "HTML", buttons)):
        logger.info("Telegram message sent to chat_id=%s", chat_id)
        return

    logger.warning(
        "Telegram rejected HTML formatting for chat_id=%s — resending as plain text",
        chat_id,
    )
    # The fallback carries the same buttons — the user still needs them.
    if not _post("sendMessage", _message_payload(chat_id, chunk, None, buttons)):
        logger.error("Telegram rejected plain text for chat_id=%s", chat_id)
        raise RuntimeError(f"Telegram rejected message for chat_id={chat_id}")

    logger.info("Telegram plain-text message sent to chat_id=%s", chat_id)


def _message_payload(chat_id, text, parse_mode=None, buttons=None):
    """Build a sendMessage payload."""
    payload = {
        "chat_id": chat_id,
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": _inline_keyboard(buttons)}
    return payload


def _inline_keyboard(buttons):
    """Turn rows of (label, callback_data) pairs into Telegram's keyboard shape."""
    return [
        [{"text": label, "callback_data": data} for label, data in row]
        for row in buttons
    ]


def _post_quietly(method, payload, context):
    """Make a call whose failure does not matter. Never raises."""
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN not configured — skipping %s", method)
        return

    try:
        if not _post(method, payload):
            logger.warning("Telegram rejected %s for %s", method, context)
    except Exception:
        logger.error("Telegram %s failed for %s", method, context)


def _post(method, payload):
    """POST one Telegram Bot API call.

    Returns:
        True if Telegram accepted it, False if Telegram answered 400.

    Raises:
        RuntimeError: On any other transport or API failure.
    """
    url = f"{BASE_URL}/{method}"
    context = payload.get("chat_id") or payload.get("callback_query_id")

    try:
        response = requests.post(url, json=payload, timeout=10)
    except requests.RequestException as e:
        # requests puts the full URL — bot token included — in its error text,
        # so log and raise the error type only. Never the message or traceback.
        error_name = type(e).__name__
        logger.error("Telegram request failed for %s: %s", context, error_name)
        raise RuntimeError(f"Telegram request failed: {error_name}") from None

    if response.status_code == 400:
        return False
    if response.status_code >= 400:
        logger.error("Telegram answered %s for %s", response.status_code, context)
        raise RuntimeError(f"Telegram answered {response.status_code}")
    return True
