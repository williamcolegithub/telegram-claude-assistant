import json
import logging

logger = logging.getLogger(__name__)


def parse_sns_sms_event(event):
    """Extract SMS fields from an SNS event triggered by End User Messaging SMS.

    Returns dict with: origination_number, message_body, message_id
    """
    record = event["Records"][0]
    sns_message = json.loads(record["Sns"]["Message"])

    return {
        "origination_number": sns_message["originationNumber"],
        "message_body": sns_message["messageBody"],
        "message_id": sns_message.get("inboundMessageId", ""),
    }
