import logging

from utils.message_parser import parse_sns_sms_event
from utils.conversation import trim_conversation_history
from services.dynamo_client import save_message, get_conversation_history, get_user_profile
from services.bedrock_client import converse
from services.sms_client import send_sms
from tools.tool_executor import pending_dismissal_reminders
from prompts.system_prompt import build_system_prompt

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def lambda_handler(event, context):
    """Handle inbound SMS via SNS trigger.

    Flow: parse SMS -> save user message -> load history -> call Bedrock -> save reply -> send SMS
    """
    sms = parse_sns_sms_event(event)
    user_id = sms["origination_number"]
    body = sms["message_body"]

    logger.info("Inbound SMS from %s: %s", user_id, body[:50])

    # Save the user's message
    save_message(user_id, "user", body)

    # Load conversation history and user profile
    history = get_conversation_history(user_id)
    history = trim_conversation_history(history)
    profile = get_user_profile(user_id)
    pending = pending_dismissal_reminders(user_id)

    # Generate response
    system_prompt = build_system_prompt(user_profile=profile, pending_reminders=pending)
    reply = converse(system_prompt, history, user_id=user_id)

    # Save and send the reply
    save_message(user_id, "assistant", reply)
    send_sms(user_id, reply)

    logger.info("Reply sent to %s: %s", user_id, reply[:50])

    return {"statusCode": 200}
