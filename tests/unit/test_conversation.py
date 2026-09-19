from utils.conversation import trim_conversation_history, _estimate_tokens


def _msg(role, text):
    return {"role": role, "content": [{"text": text}]}


def test_trim_under_limit_returns_all():
    messages = [_msg("user", "hi"), _msg("assistant", "hello")]
    result = trim_conversation_history(messages, max_tokens=1000)
    assert len(result) == 2


def test_trim_removes_oldest_first():
    messages = [
        _msg("user", "a" * 4000),
        _msg("assistant", "b" * 4000),
        _msg("user", "c" * 400),
        _msg("assistant", "d" * 400),
    ]
    result = trim_conversation_history(messages, max_tokens=500)
    # Should have trimmed the first two large messages
    assert len(result) <= 2
    assert result[0]["role"] == "user"


def test_trim_ensures_first_message_is_user():
    messages = [
        _msg("assistant", "orphan reply"),
        _msg("user", "hi"),
        _msg("assistant", "hello"),
    ]
    result = trim_conversation_history(messages, max_tokens=10000)
    assert result[0]["role"] == "user"


def test_estimate_tokens():
    messages = [_msg("user", "a" * 400)]  # 400 chars = ~100 tokens
    assert _estimate_tokens(messages) == 100


def test_trim_empty_list():
    result = trim_conversation_history([], max_tokens=1000)
    assert result == []


def test_estimate_tokens_skips_non_text_blocks():
    """Non-text content blocks (e.g., toolUse) should be ignored in token estimation."""
    messages = [
        {
            "role": "assistant",
            "content": [
                {"text": "a" * 400},
                {"toolUse": {"toolUseId": "t1", "name": "save_list", "input": {}}},
            ],
        },
        {
            "role": "user",
            "content": [
                {"toolResult": {"toolUseId": "t1", "content": [{"text": "ok"}]}},
            ],
        },
    ]
    # Only the first text block counts: 400 chars / 4 = 100 tokens
    assert _estimate_tokens(messages) == 100
