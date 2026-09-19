import logging

from utils.telegram_parser import parse_telegram_webhook
from utils.conversation import trim_conversation_history
from services.dynamo_client import save_message, get_conversation_history, get_user_profile
from services.bedrock_client import converse
from services.telegram_client import send_telegram_message
from prompts.system_prompt import build_system_prompt

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def lambda_handler(event, context):
    """Handle inbound Telegram message via API Gateway webhook.

    Always returns 200 to prevent Telegram from retrying.
    """
    try:
        msg = parse_telegram_webhook(event)
        user_id = msg["user_id"]
        chat_id = msg["chat_id"]
        text = msg["message_text"]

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

        # Save and send the reply
        save_message(user_id, "assistant", reply)
        send_telegram_message(chat_id, reply)

        logger.info("Reply sent to %s: %s", user_id, reply[:50])

    except Exception:
        logger.exception("Error handling Telegram webhook")

    # Always return 200 to prevent Telegram retries
    return {"statusCode": 200}
