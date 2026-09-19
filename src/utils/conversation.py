import logging

logger = logging.getLogger(__name__)

# Rough estimate: 1 token ~ 4 characters
MAX_ESTIMATED_TOKENS = 8000
CHARS_PER_TOKEN = 4


def trim_conversation_history(messages, max_tokens=MAX_ESTIMATED_TOKENS):
    """Trim oldest messages to stay under the token estimate.

    Ensures the first message has role "user" (Bedrock Converse API requirement).
    Returns a new list — does not mutate the input.
    """
    trimmed = list(messages)

    while _estimate_tokens(trimmed) > max_tokens and len(trimmed) > 1:
        trimmed.pop(0)

    # Converse API requires first message role to be "user"
    while trimmed and trimmed[0]["role"] != "user":
        trimmed.pop(0)

    if not trimmed:
        logger.warning("Conversation trimmed to empty — no user messages found")

    return trimmed


def _estimate_tokens(messages):
    total_chars = sum(
        len(block["text"])
        for msg in messages
        for block in msg.get("content", [])
        if "text" in block
    )
    return total_chars // CHARS_PER_TOKEN
