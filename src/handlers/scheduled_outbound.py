import logging
from datetime import datetime, timezone

from services.dynamo_client import (
    get_active_reminders,
    get_conversation_history,
    get_user_profile,
    save_message,
    update_reminder_last_sent,
    update_user_data,
)
from services.bedrock_client import converse
from services.sms_client import send_sms
from services.telegram_client import send_telegram_message
from prompts.system_prompt import build_reminder_prompt
from utils.conversation import trim_conversation_history

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Minimum hours between reminder sends
MIN_HOURS_BETWEEN_SENDS = 1


def lambda_handler(event, context):
    """Handle scheduled EventBridge trigger to send proactive reminders.

    Flow: query active reminders -> check if due -> load user context ->
          generate personalized message -> send via correct channel
    """
    reminders = get_active_reminders()
    logger.info("Found %d active reminders", len(reminders))

    now = datetime.now(timezone.utc)
    sent_count = 0

    for reminder in reminders:
        if not _is_due(reminder, now):
            continue

        user_id = reminder["phone_number"]
        channel = "telegram" if user_id.startswith("tg:") else "sms"

        # Build context-rich prompt
        system_prompt = _build_context_prompt(reminder, user_id, channel)

        # Generate a personalized reminder message
        messages = [
            {"role": "user", "content": [{"text": "Send the reminder now."}]}
        ]
        message = converse(system_prompt, messages)

        # Route to the correct channel
        if channel == "telegram":
            chat_id = user_id[3:]  # strip "tg:" prefix
            send_telegram_message(chat_id, message)
        else:
            send_sms(user_id, message)

        save_message(user_id, "assistant", message)
        update_reminder_last_sent(user_id, reminder["data_type"])

        # One-off reminders fire once, then deactivate.
        if reminder.get("one_off") == "true":
            update_user_data(user_id, reminder["data_type"], active="false")

        logger.info("Reminder sent to %s via %s: %s", user_id, channel, message[:50])
        sent_count += 1

    logger.info("Sent %d reminders", sent_count)
    return {"statusCode": 200, "remindersSent": sent_count}


def _build_context_prompt(reminder, user_id, channel):
    """Build a reminder prompt enriched with user lists, profile, and recent history."""
    prompt = build_reminder_prompt(reminder, channel=channel)

    # Load user profile
    profile = get_user_profile(user_id)
    if profile:
        parts = []
        if profile.get("name"):
            parts.append(f"Name: {profile['name']}")
        if profile.get("preferences"):
            parts.append(f"Preferences: {profile['preferences']}")
        if profile.get("goals"):
            parts.append(f"Goals: {profile['goals']}")
        if parts:
            prompt += "\n\nUSER PROFILE:\n" + "\n".join(parts)

    # Load today's task focus (overdue / due today / high priority)
    today_text = _load_today_focus(user_id)
    if today_text:
        prompt += "\n\nTODAY'S FOCUS:\n" + today_text

    # Load user's saved lists and notes
    lists_text, notes_text = _load_user_knowledge(user_id)
    if lists_text:
        prompt += "\n\nUSER'S SAVED LISTS:\n" + lists_text
    if notes_text:
        prompt += "\n\nUSER'S SAVED NOTES:\n" + notes_text

    # Load recent conversation history for context
    history = get_conversation_history(user_id, limit=20)
    history = trim_conversation_history(history, max_tokens=2000)
    if history:
        convo_lines = []
        for msg in history[-10:]:  # last 10 messages max
            role = msg["role"]
            text = msg["content"][0]["text"][:200]  # truncate long messages
            convo_lines.append(f"{role}: {text}")
        prompt += "\n\nRECENT CONVERSATION:\n" + "\n".join(convo_lines)

    prompt += (
        "\n\nUse all the context above to send a thoughtful, personalized message. "
        "Reference specific items from their lists and recent conversations. "
        "Tell them what to focus on today."
    )

    return prompt


def _load_today_focus(user_id):
    """Format today's overdue / due-today / high-priority open tasks for the brief."""
    from services.dynamo_client import query_user_data_by_prefix
    from utils.clock import today_eastern_str

    today = today_eastern_str()
    overdue, due_today, other = [], [], []
    for item in query_user_data_by_prefix(user_id, "task#"):
        if item.get("status") == "done":
            continue
        desc = item.get("description", "")
        due = item.get("due", "")
        priority = item.get("priority", "normal")
        label = desc + (f" (due {due})" if due else "") + (" [HIGH]" if priority == "high" else "")
        if due and due < today:
            overdue.append(label)
        elif due and due == today:
            due_today.append(label)
        else:
            other.append(label)

    sections = []
    if overdue:
        sections.append("OVERDUE:\n" + "\n".join(f"- {x}" for x in overdue))
    if due_today:
        sections.append("DUE TODAY:\n" + "\n".join(f"- {x}" for x in due_today))
    if other:
        sections.append("OTHER OPEN TASKS:\n" + "\n".join(f"- {x}" for x in other[:15]))
    return "\n\n".join(sections)


def _load_user_knowledge(user_id):
    """Load all saved lists and notes for a user from DynamoDB.

    Returns a (lists_text, notes_text) tuple of formatted strings.
    """
    from services.dynamo_client import get_all_user_data

    list_lines = []
    note_lines = []
    for item in get_all_user_data(user_id):
        dt = item.get("data_type", "")
        if dt.startswith("list#"):
            items = item.get("items", [])
            list_lines.append(f"- {dt[5:]}: {', '.join(items[:20])}")
        elif dt.startswith("note#"):
            topic = item.get("topic", "general")
            text = item.get("text", "")[:200]
            note_lines.append(f"- [{topic}] {text}")

    return "\n".join(list_lines), "\n".join(note_lines)


def _is_due(reminder, now):
    """Check if a reminder should fire based on its schedule and last_sent time."""
    # One-off reminders: fire once, when the target time has passed.
    remind_at = reminder.get("remind_at")
    if remind_at:
        if reminder.get("last_sent"):
            return False
        try:
            target = datetime.fromisoformat(remind_at)
        except ValueError:
            return False
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return now >= target.astimezone(timezone.utc)

    last_sent = reminder.get("last_sent")
    if not last_sent:
        return True

    last_sent_dt = datetime.fromisoformat(last_sent)
    hours_since = (now - last_sent_dt).total_seconds() / 3600

    # Use the reminder's interval if set, otherwise default minimum
    interval = float(reminder.get("interval_hours", MIN_HOURS_BETWEEN_SENDS))
    return hours_since >= interval
