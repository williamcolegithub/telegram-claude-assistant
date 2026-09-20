import os
import logging

import boto3

from services.telegram_client import send_telegram_message

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# What each registration status means for the owner, in one line.
STATUS_NOTES = {
    "CREATED": "Created but not submitted yet.",
    "SUBMITTED": "Submitted and waiting for review.",
    "REVIEWING": "The carriers are reviewing it.",
    "REQUIRES_AUTHENTICATION": "Waiting on a verification step from you.",
    "REQUIRES_UPDATES": "Denied. The form needs changes before it can be resubmitted.",
    "PROVISIONING": "Approved and being set up.",
    "COMPLETE": "Approved.",
    "CLOSED": "Closed.",
    "DELETED": "Deleted.",
}


def lambda_handler(event, context):
    """Tell the owner on Telegram when a phone number registration changes status.

    Triggered by the EventBridge "Registration Status Change" event that
    AWS End User Messaging SMS publishes. Nothing else announces these
    changes, and a carrier review can take weeks.
    """
    details = (event.get("detail") or {}).get("registrationDetails") or {}
    status = details.get("currentStatus", "UNKNOWN")
    registration_id = details.get("registrationId", "")
    version = details.get("registrationVersionNumber")

    logger.info("Registration %s version %s is now %s", registration_id, version, status)

    lines = [
        "Phone number registration update",
        f"Status: {status}",
        STATUS_NOTES.get(status, ""),
        f"Type: {details.get('registrationType', 'unknown')}, version {version}",
    ]
    if status == "REQUIRES_UPDATES":
        reasons = _denied_reasons(registration_id, version)
        if reasons:
            lines.append("Reasons:")
            lines.extend(f"- {reason}" for reason in reasons)
    message = "\n".join(line for line in lines if line)

    sent = 0
    for chat_id in _owner_chat_ids():
        try:
            send_telegram_message(chat_id, message)
            sent += 1
        except Exception:
            logger.exception("Could not send registration update to chat_id=%s", chat_id)

    return {"statusCode": 200, "status": status, "notified": sent}


def _owner_chat_ids():
    """The chats on the allow list are the owners; they get the update."""
    raw = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "")
    chat_ids = [entry.strip() for entry in raw.split(",") if entry.strip()]
    if not chat_ids:
        logger.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty — nobody to notify")
    return chat_ids


def _denied_reasons(registration_id, version):
    """The reviewer's reasons for a denied version. Never raises."""
    if not registration_id or version is None:
        return []

    try:
        client = boto3.client("pinpoint-sms-voice-v2")
        response = client.describe_registration_versions(
            RegistrationId=registration_id, VersionNumbers=[int(version)]
        )
        reasons = []
        for item in response.get("RegistrationVersions", []):
            for denied in item.get("DeniedReasons") or []:
                text = denied.get("Reason", "")
                detail = denied.get("LongDescription") or denied.get("ShortDescription")
                reasons.append(f"{text}: {detail}" if detail else text)
        return reasons
    except Exception:
        logger.exception("Could not read denial reasons for %s", registration_id)
        return []
