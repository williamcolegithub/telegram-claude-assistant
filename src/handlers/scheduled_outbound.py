import logging

from services.dynamo_client import (
    claim_reminder,
    get_active_reminders,
    get_conversation_history,
    get_user_profile,
    save_message,
    update_reminder_last_sent,
    update_user_data,
)
from services.bedrock_client import FALLBACK_MESSAGE, converse
from services.sms_client import send_sms
from services.telegram_client import send_telegram_message
from prompts.system_prompt import build_reminder_prompt
from utils.clock import (
    in_quiet_hours,
    now_utc,
    reminder_is_briefing,
    reminder_schedule_kind,
    next_fire_after_send,
    reminder_fire_time,
)
from utils.conversation import trim_conversation_history

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Failed sends are retried on later runs; after this many the reminder is parked.
MAX_SEND_ATTEMPTS = 3


def lambda_handler(event, context):
    """Handle scheduled EventBridge trigger to send proactive reminders.

    Runs every minute. Flow: query active reminders -> check if due ->
    claim the reminder atomically -> generate a message -> send it on the
    user's channel. One reminder failing never stops the others.
    """
    reminders = get_active_reminders()
    logger.info("Found %d active reminders", len(reminders))

    now = now_utc()
    sent_count = 0

    for reminder in reminders:
        try:
            if _process_reminder(reminder, now):
                sent_count += 1
        except Exception:
            logger.exception(
                "Reminder loop error for %s/%s",
                reminder.get("phone_number"),
                reminder.get("data_type"),
            )

    logger.info("Sent %d reminders", sent_count)
    return {"statusCode": 200, "remindersSent": sent_count}


def _process_reminder(reminder, now):
    """Send one due reminder. Returns True when a message went out."""
    fire_at = reminder_fire_time(reminder, now)
    if fire_at is None or now < fire_at:
        return False

    # Interval slots are never scheduled inside quiet hours, but a slot missed
    # earlier (first run after a deploy, an outage) would otherwise be caught
    # up the moment we see it — even at 3 AM. Hold it until quiet hours end.
    if reminder_schedule_kind(reminder) == "interval" and in_quiet_hours(now):
        return False

    user_id = reminder["phone_number"]
    data_type = reminder["data_type"]
    expected = reminder.get("next_fire_at")

    # Write the post-send state first, conditional on nothing else having
    # claimed this reminder. Legacy rows are migrated by this same write.
    next_fire = next_fire_after_send(reminder, now, fire_at)
    new_state = {
        "schedule_kind": reminder_schedule_kind(reminder),
        "briefing": "true" if reminder_is_briefing(reminder) else "false",
    }
    if next_fire is None:
        new_state["active"] = "false"
        new_state["next_fire_at"] = fire_at.isoformat()
    else:
        new_state["next_fire_at"] = next_fire.isoformat()

    if not claim_reminder(user_id, data_type, expected, new_state):
        logger.info("Reminder %s/%s already claimed by another run", user_id, data_type)
        return False

    try:
        _send_reminder(reminder, user_id)
    except Exception:
        logger.exception("Reminder send failed for %s/%s", user_id, data_type)
        _record_failure(reminder, user_id, data_type, fire_at)
        return False

    update_reminder_last_sent(user_id, data_type)
    if reminder.get("attempts"):
        update_user_data(user_id, data_type, attempts=0)
    return True


def _send_reminder(reminder, user_id):
    """Generate the reminder message and deliver it on the user's channel."""
    channel = "telegram" if user_id.startswith("tg:") else "sms"
    message = _generate_message(reminder, user_id, channel)

    if channel == "telegram":
        chat_id = user_id[3:]  # strip "tg:" prefix
        send_telegram_message(chat_id, message)
    else:
        send_sms(user_id, message)

    logger.info("Reminder sent to %s via %s: %s", user_id, channel, message[:50])

    # The message is already delivered — a history write failing here must not
    # raise, or the failure path would retry and send the reminder twice.
    try:
        save_message(user_id, "assistant", message)
    except Exception:
        logger.exception("Could not save sent reminder to history for %s", user_id)


def _generate_message(reminder, user_id, channel):
    """Ask Claude for the reminder text, falling back to the plain description.

    Briefing reminders get the full-context prompt; everything else gets the
    short prompt so "lift weights" doesn't arrive as a life review.
    """
    if reminder_is_briefing(reminder):
        system_prompt = _build_context_prompt(reminder, user_id, channel)
    else:
        system_prompt = build_reminder_prompt(reminder, channel=channel)

    messages = [{"role": "user", "content": [{"text": "Send the reminder now."}]}]
    message = converse(system_prompt, messages)

    # Never send Claude's apology as a reminder — send the reminder itself.
    if not message or not message.strip() or message == FALLBACK_MESSAGE:
        return f"Reminder: {reminder.get('description', '')}".strip()
    return message


def _record_failure(reminder, user_id, data_type, fire_at):
    """Restore the pre-claim fire time so the next run retries, and count the failure."""
    try:
        attempts = int(reminder.get("attempts", 0)) + 1
    except (TypeError, ValueError):
        attempts = 1

    if attempts >= MAX_SEND_ATTEMPTS:
        update_user_data(
            user_id, data_type, attempts=attempts, active="false", status="failed"
        )
        logger.error(
            "Reminder %s/%s failed %d times; deactivated", user_id, data_type, attempts
        )
        return

    update_user_data(
        user_id,
        data_type,
        attempts=attempts,
        active="true",
        next_fire_at=fire_at.isoformat(),
    )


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
