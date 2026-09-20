import os
import hmac
import logging

from utils.telegram_parser import parse_telegram_webhook
from utils.conversation import trim_conversation_history
from services.dynamo_client import save_message, get_conversation_history, get_user_profile
from services.bedrock_client import converse
from services.telegram_client import (
    answer_callback_query,
    remove_buttons,
    send_telegram_message,
)
from tools.tool_executor import (
    dismiss_reminder,
    pending_dismissal_reminders,
    snooze_reminder,
)
from prompts.system_prompt import build_system_prompt

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Telegram sends this header on every update when the webhook was registered
# with a secret_token. API Gateway 2.0 lowercases header names.
SECRET_TOKEN_HEADER = "x-telegram-bot-api-secret-token"

APOLOGY_TEXT = "Sorry, something went wrong on my side. Please try again."
EMPTY_REPLY_TEXT = "Sorry, I didn't have an answer for that. Could you rephrase?"

# Toast text shown on the button itself. Telegram gives it one short line.
STALE_BUTTON_TEXT = "That reminder is no longer active"


def lambda_handler(event, context):
    """Handle inbound Telegram message via API Gateway webhook.

    Returns 403 for unauthenticated requests, otherwise always 200 to prevent
    Telegram from retrying.
    """
    if not _is_authentic(event):
        return {"statusCode": 403}

    chat_id = None
    try:
        msg = parse_telegram_webhook(event)
        user_id = msg["user_id"]
        chat_id = msg["chat_id"]
        text = msg["message_text"]

        if not _is_allowed_chat(chat_id):
            return {"statusCode": 200}

        # A button press is handled here and answered without asking Claude.
        if msg.get("callback_id"):
            _handle_button(msg)
            return {"statusCode": 200}

        if not text:
            logger.info("Ignoring non-text Telegram update")
            return {"statusCode": 200}

        logger.info("Inbound Telegram from %s: %s", user_id, text[:50])

        # Save the user's message
        save_message(user_id, "user", text)

        # Load conversation history and user profile
        history = get_conversation_history(user_id)
        history = trim_conversation_history(history)
        profile = get_user_profile(user_id)
        pending = pending_dismissal_reminders(user_id)

        # Generate response
        system_prompt = build_system_prompt(
            user_profile=profile, channel="telegram", pending_reminders=pending
        )
        reply = converse(system_prompt, history, user_id=user_id)

        # Never send an empty message — Telegram rejects those
        if not reply or not reply.strip():
            logger.warning("Empty reply from Claude for %s — using fallback", user_id)
            reply = EMPTY_REPLY_TEXT

        # Save and send the reply
        save_message(user_id, "assistant", reply)
        send_telegram_message(chat_id, reply)

        logger.info("Reply sent to %s: %s", user_id, reply[:50])

    except Exception:
        logger.exception("Error handling Telegram webhook")
        _send_apology(chat_id)

    # Always return 200 to prevent Telegram retries
    return {"statusCode": 200}


def _handle_button(msg):
    """Run a Done or Snooze button press. No Claude call, and never raises.

    The toast goes back on the button, the keyboard comes off the message it
    belonged to, and a line goes into the history so later replies know what
    happened.
    """
    toast, history_line = STALE_BUTTON_TEXT, ""
    try:
        toast, history_line = _run_button_action(
            msg["user_id"], msg.get("callback_data", "")
        )
    except Exception:
        logger.exception("Button press failed for %s", msg.get("user_id"))

    answer_callback_query(msg["callback_id"], toast)
    remove_buttons(msg["chat_id"], msg.get("message_id"))

    if history_line:
        try:
            save_message(msg["user_id"], "assistant", history_line)
        except Exception:
            logger.exception("Could not save button result for %s", msg["user_id"])


def _run_button_action(user_id, data):
    """Apply one button press. Returns the (toast, history line) to show.

    Malformed or stale callback data gets the "no longer active" toast and
    writes nothing.
    """
    parts = data.split(":")

    if parts[0] == "rd" and len(parts) == 2:
        result = dismiss_reminder(user_id, parts[1])
        if result.get("status") != "dismissed":
            return STALE_BUTTON_TEXT, ""
        description = result["dismissed"][0]["description"]
        return "Done ✅", f"✅ Marked done: {description}"

    if parts[0] == "rs" and len(parts) == 3:
        minutes = _int_or_none(parts[2])
        result = snooze_reminder(user_id, parts[1], minutes)
        if result.get("status") != "snoozed":
            return STALE_BUTTON_TEXT, ""
        description = result["snoozed"][0]["description"]
        label = f"{result['minutes']} min"
        return f"Snoozed {label} \U0001F4A4", f"\U0001F4A4 Snoozed {label}: {description}"

    logger.info("Unrecognized callback data from %s", user_id)
    return STALE_BUTTON_TEXT, ""


def _int_or_none(value):
    """Parse a callback-data number; None lets the snooze default apply."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_authentic(event):
    """Check the Telegram secret token header. Fails closed."""
    expected = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected:
        logger.warning("TELEGRAM_WEBHOOK_SECRET not configured — rejecting webhook")
        return False

    provided = _find_header(event, SECRET_TOKEN_HEADER)
    if not provided:
        logger.warning("Telegram webhook rejected: secret token header missing")
        return False

    # Compare as bytes: compare_digest raises on non-ASCII str input
    if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        logger.warning("Telegram webhook rejected: secret token mismatch")
        return False

    return True


def _find_header(event, name):
    """Look a header up case-insensitively."""
    headers = event.get("headers") or {}
    for key, value in headers.items():
        if key.lower() == name:
            return value
    return None


def _is_allowed_chat(chat_id):
    """Check the chat against TELEGRAM_ALLOWED_CHAT_IDS (empty allows all)."""
    raw = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "")
    allowed = [entry.strip() for entry in raw.split(",") if entry.strip()]

    if not allowed:
        logger.warning("TELEGRAM_ALLOWED_CHAT_IDS not configured — allowing all chats")
        return True

    if chat_id not in allowed:
        logger.info("Ignoring Telegram update from chat_id=%s (not allowed)", chat_id)
        return False

    return True


def _send_apology(chat_id):
    """Tell the owner something broke. Never raises."""
    if not chat_id:
        return

    try:
        send_telegram_message(chat_id, APOLOGY_TEXT)
    except Exception:
        logger.exception("Could not send apology to chat_id=%s", chat_id)
