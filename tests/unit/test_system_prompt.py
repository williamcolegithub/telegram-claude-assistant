import pytest

from prompts.system_prompt import (
    CORE_SYSTEM_PROMPT_SMS,
    CORE_SYSTEM_PROMPT_TELEGRAM,
    TOOLS_DESCRIPTION,
    build_system_prompt,
)

CORE_PROMPTS = [CORE_SYSTEM_PROMPT_SMS, CORE_SYSTEM_PROMPT_TELEGRAM]


@pytest.mark.parametrize("prompt", CORE_PROMPTS)
def test_core_prompts_drop_fake_confirmation(prompt):
    assert "it's been noted" not in prompt


@pytest.mark.parametrize("prompt", CORE_PROMPTS)
def test_core_prompts_require_tool_before_confirming(prompt):
    assert "MUST call the reminder tool" in prompt
    assert "only after the tool reports success" in prompt
    assert "exact date and time the tool returned" in prompt


def test_sms_prompt_still_forbids_markdown_and_emoji():
    assert "No markdown" in CORE_SYSTEM_PROMPT_SMS
    assert "no emoji" in CORE_SYSTEM_PROMPT_SMS


def test_telegram_prompt_still_allows_markdown_and_emoji():
    assert "Markdown formatting is allowed" in CORE_SYSTEM_PROMPT_TELEGRAM
    assert "Emoji are welcome" in CORE_SYSTEM_PROMPT_TELEGRAM


def test_tool_usage_rules_forbid_unconfirmed_claims():
    assert (
        "NEVER tell the user something was saved, scheduled, completed, or deleted "
        "unless the matching tool call succeeded in this same turn." in TOOLS_DESCRIPTION
    )


def test_tasks_line_documents_complete_task_matching():
    assert "Pass the task_id you got from list_tasks/get_today/get_overview" in TOOLS_DESCRIPTION
    assert "unique partial match" in TOOLS_DESCRIPTION


def test_build_system_prompt_includes_date_tools_and_profile():
    prompt = build_system_prompt(
        {"name": "Sam", "preferences": "short answers", "goals": "run a 5k"}
    )
    assert "CURRENT DATE/TIME (US Eastern):" in prompt
    assert "TOOLS:" in prompt
    assert "USER CONTEXT:" in prompt
    assert "User's name: Sam" in prompt
    assert "User preferences: short answers" in prompt
    assert "User goals: run a 5k" in prompt


def test_build_system_prompt_picks_channel_prompt():
    assert build_system_prompt(channel="telegram").startswith(
        "You are a helpful Telegram assistant."
    )
    assert build_system_prompt().startswith("You are a helpful SMS assistant.")


def test_core_prompts_say_the_bot_can_message_on_its_own():
    # The bot once told the user it could not send timed messages, then kept
    # repeating that from its own chat history. The prompt must overrule it.
    for prompt in (CORE_SYSTEM_PROMPT_SMS, CORE_SYSTEM_PROMPT_TELEGRAM):
        assert "You CAN message the user on your own" in prompt
        assert "Never say you cannot send timed or proactive messages" in prompt
        assert "they were wrong" in prompt


def test_reminder_prompt_carries_the_current_time():
    from prompts.system_prompt import build_reminder_prompt

    for channel in ("sms", "telegram"):
        prompt = build_reminder_prompt({"description": "Stretch"}, channel=channel)
        assert "CURRENT DATE/TIME (US Eastern)" in prompt
        assert "Match any greeting to this time of day" in prompt


# --- reminders awaiting dismissal ---

PENDING = [{"reminder_id": "abc12345", "description": "Take meds", "nag": "every 5 minutes"}]


def test_pending_block_is_absent_without_pending_reminders():
    for pending in (None, []):
        prompt = build_system_prompt(pending_reminders=pending)
        assert "REMINDERS AWAITING DISMISSAL" not in prompt


def test_pending_block_lists_each_reminder_and_the_instruction():
    prompt = build_system_prompt(pending_reminders=PENDING)

    assert "REMINDERS AWAITING DISMISSAL:" in prompt
    assert "- Take meds (reminder_id: abc12345)" in prompt
    assert "call dismiss_reminder before replying" in prompt
    assert "call snooze_reminder" in prompt


def test_pending_block_does_not_disturb_the_rest_of_the_prompt():
    prompt = build_system_prompt(pending_reminders=PENDING, channel="telegram")
    assert "You CAN message the user on your own" in prompt
    assert "TOOLS:" in prompt


def test_tools_description_covers_dismiss_and_snooze():
    assert "dismiss_reminder" in TOOLS_DESCRIPTION
    assert "snooze_reminder" in TOOLS_DESCRIPTION
    assert "until I dismiss it" in TOOLS_DESCRIPTION
