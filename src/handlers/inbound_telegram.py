import os
import hmac
import logging

from utils.telegram_parser import parse_telegram_webhook
from utils.conversation import trim_conversation_history
from services.dynamo_client import save_message, get_conversation_history, get_user_profile
from services.bedrock_client import converse
from services.telegram_client import send_telegram_message
from prompts.system_prompt import build_system_prompt

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Telegram sends this header on every update when the webhook was registered
# with a secret_token. API Gateway 2.0 lowercases header names.
SECRET_TOKEN_HEADER = "x-telegram-bot-api-secret-token"

APOLOGY_TEXT = "Sorry, something went wrong on my side. Please try again."
EMPTY_REPLY_TEXT = "Sorry, I didn't have an answer for that. Could you rephrase?"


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

        # Generate response
        system_prompt = build_system_prompt(user_profile=profile, channel="telegram")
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
