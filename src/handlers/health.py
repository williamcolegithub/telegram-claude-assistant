"""Tell the owner on Telegram when something is down.

Three entry points:
- alarm_handler: a CloudWatch alarm changed state (through SNS).
- heartbeat_handler: a machine at home says it is alive.
- heartbeat_check_handler: on a schedule, find machines that went quiet.
"""

import hmac
import json
import logging
import os
import re

from services.dynamo_client import (
    get_heartbeats,
    get_user_data,
    put_user_data,
    update_user_data,
)
from services.telegram_client import send_telegram_message
from utils.clock import now_utc, parse_utc

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# API Gateway 2.0 lowercases header names.
SECRET_HEADER = "x-heartbeat-secret"

NAME_PATTERN = re.compile(r"^[a-z0-9-]{1,40}$")

HEARTBEAT_TYPE = "heartbeat"
DEFAULT_QUIET_MINUTES = 45

# Alarm reasons can be long. One short line is enough on a phone.
MAX_REASON_LENGTH = 300

FUNCTION_PREFIX = "sms-assistant-"
FUNCTION_SUFFIXES = ("-dev", "-prod")


# ---------------------------------------------------------------------------
# Alarms
# ---------------------------------------------------------------------------


def alarm_handler(event, context):
    """Text the owner when a CloudWatch alarm goes off or clears."""
    sent = 0
    for record in event.get("Records") or []:
        try:
            alarm = json.loads(record["Sns"]["Message"])
            message = _alarm_text(alarm)
        except Exception:
            logger.exception("Skipping an alarm message that could not be read")
            continue
        if message:
            sent += _notify_owners(message)
    return {"statusCode": 200, "notified": sent}


def _alarm_text(alarm):
    """The text for one alarm state change, or None when it is not worth sending."""
    new_state = alarm["NewStateValue"]
    old_state = alarm.get("OldStateValue")
    name = _readable_function_name(alarm)

    if new_state == "ALARM":
        reason = str(alarm.get("NewStateReason") or "").strip()
        if len(reason) > MAX_REASON_LENGTH:
            reason = reason[: MAX_REASON_LENGTH - 3] + "..."
        lines = [f"ALARM: {name} is failing."]
        if reason:
            lines.append(f"Reason: {reason}")
        return "\n".join(lines)

    if new_state == "OK" and old_state == "ALARM":
        return f"Back to normal: {name}."

    logger.info("Ignoring alarm change %s -> %s for %s", old_state, new_state, name)
    return None


def _readable_function_name(alarm):
    """The function name without the stack prefix and environment suffix."""
    name = ""
    dimensions = (alarm.get("Trigger") or {}).get("Dimensions") or []
    for dimension in dimensions:
        if dimension.get("name") == "FunctionName":
            name = dimension.get("value") or ""
    if not name:
        return alarm.get("AlarmName") or "unknown"

    if name.startswith(FUNCTION_PREFIX):
        name = name[len(FUNCTION_PREFIX):]
    for suffix in FUNCTION_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name


# ---------------------------------------------------------------------------
# Heartbeats
# ---------------------------------------------------------------------------


def heartbeat_handler(event, context):
    """Record that a machine checked in. POST /heartbeat/{name}."""
    if not _is_authentic(event):
        return {"statusCode": 403}

    name = (event.get("pathParameters") or {}).get("name") or ""
    if not NAME_PATTERN.match(name):
        return {"statusCode": 400, "body": "bad name"}

    now = now_utc()
    previous = get_user_data(_heartbeat_key(name), HEARTBEAT_TYPE) or {}
    down_alerted = bool(previous.get("down_alerted"))

    if down_alerted:
        lines = [f"{name} is checking in again."]
        quiet_for = _quiet_for(previous, now)
        if quiet_for:
            lines.append(f"It was quiet for {quiet_for}.")
        # Clear the flag either way: the machine is back, and a missed
        # "back" text matters less than a stuck flag.
        _notify_owners("\n".join(lines))
        down_alerted = False

    put_user_data(
        _heartbeat_key(name),
        HEARTBEAT_TYPE,
        last_seen=now.isoformat(),
        active="true",
        down_alerted=down_alerted,
    )
    return {"statusCode": 200, "body": "ok"}


def heartbeat_check_handler(event, context):
    """Text the owner about each machine that stopped checking in."""
    now = now_utc()
    quiet_minutes = _quiet_minutes()
    alerted = 0

    for row in get_heartbeats():
        key = row.get("phone_number", "")
        name = key[len("heartbeat#"):] if key.startswith("heartbeat#") else key
        if row.get("down_alerted") is True:
            continue
        try:
            last_seen = parse_utc(row["last_seen"])
        except Exception:
            logger.warning("Skipping heartbeat %s: last_seen is missing or bad", name)
            continue

        quiet_seconds = (now - last_seen).total_seconds()
        if quiet_seconds <= quiet_minutes * 60:
            continue

        message = (
            f"{name} has not checked in for {_duration_words(quiet_seconds)}. "
            "It may be offline, so the scripts on it are not running."
        )
        # Set the flag only after a send works, so a failed send retries next run.
        if _notify_owners(message) > 0:
            update_user_data(key, HEARTBEAT_TYPE, down_alerted=True)
            alerted += 1

    return {"statusCode": 200, "alerted": alerted}


def _heartbeat_key(name):
    return f"heartbeat#{name}"


def _quiet_minutes():
    try:
        value = int(os.environ.get("HEARTBEAT_QUIET_MINUTES", DEFAULT_QUIET_MINUTES))
    except ValueError:
        return DEFAULT_QUIET_MINUTES
    return value if value > 0 else DEFAULT_QUIET_MINUTES


def _quiet_for(row, now):
    """How long the row was quiet, in words, or None if last_seen is unusable."""
    try:
        return _duration_words((now - parse_utc(row["last_seen"])).total_seconds())
    except Exception:
        return None


def _duration_words(seconds):
    """Plain words for a duration, such as "3 hours 10 minutes"."""
    minutes = max(int(seconds // 60), 0)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    parts = []
    if days:
        parts.append(f"{days} day" + ("s" if days != 1 else ""))
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes or not parts:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    return " ".join(parts)


def _is_authentic(event):
    """Check the heartbeat secret header. Fails closed."""
    expected = os.environ.get("HEARTBEAT_SECRET", "")
    if not expected:
        logger.warning("HEARTBEAT_SECRET not configured, rejecting heartbeat")
        return False

    headers = event.get("headers") or {}
    provided = ""
    for key, value in headers.items():
        if key.lower() == SECRET_HEADER:
            provided = value or ""
    if not provided:
        logger.warning("Heartbeat rejected: secret header missing")
        return False

    # Compare as bytes: compare_digest raises on non-ASCII str input
    if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        logger.warning("Heartbeat rejected: secret mismatch")
        return False
    return True


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


def _notify_owners(message):
    """Send to every owner. Returns how many sends worked. Never raises."""
    sent = 0
    for chat_id in _owner_chat_ids():
        try:
            send_telegram_message(chat_id, message)
            sent += 1
        except Exception:
            logger.exception("Could not send health alert to chat_id=%s", chat_id)
    return sent


def _owner_chat_ids():
    """The chats on the allow list are the owners."""
    raw = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "")
    chat_ids = [entry.strip() for entry in raw.split(",") if entry.strip()]
    if not chat_ids:
        logger.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty, nobody to notify")
    return chat_ids
