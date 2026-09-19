import os
import logging

import boto3

logger = logging.getLogger(__name__)

_client = boto3.client("pinpoint-sms-voice-v2")
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "")


def send_sms(destination_number, message_body):
    """Send an SMS message via End User Messaging SMS.

    Args:
        destination_number: E.164 formatted phone number (e.g. +15551234567).
        message_body: Text content to send.
    """
    if not PHONE_NUMBER_ID:
        logger.error("PHONE_NUMBER_ID not configured — cannot send SMS")
        return

    try:
        response = _client.send_text_message(
            DestinationPhoneNumber=destination_number,
            OriginationIdentity=PHONE_NUMBER_ID,
            MessageBody=message_body,
            MessageType="TRANSACTIONAL",
        )
        logger.info(
            "SMS sent to %s, message_id=%s",
            destination_number,
            response.get("MessageId", "unknown"),
        )
    except Exception:
        logger.exception("Failed to send SMS to %s", destination_number)
        raise
