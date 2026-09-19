from unittest.mock import patch, MagicMock, call
from services.bedrock_client import converse, FALLBACK_MESSAGE, _extract_text


def _mock_response(text="Test reply", stop_reason="end_turn"):
    return {
        "output": {
            "message": {
                "role": "assistant",
                "content": [{"text": text}],
            }
        },
        "stopReason": stop_reason,
    }


def _mock_tool_use_response(tool_use_id="t1", tool_name="save_list", tool_input=None):
    return {
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {"text": "Let me save that list for you."},
                    {
                        "toolUse": {
                            "toolUseId": tool_use_id,
                            "name": tool_name,
                            "input": tool_input or {"name": "groceries", "items": ["milk"]},
                        }
                    },
                ],
            }
        },
        "stopReason": "tool_use",
    }


# --- Basic converse (no tools) ---

@patch("services.bedrock_client._client")
def test_converse_returns_response(mock_client):
    mock_client.converse.return_value = _mock_response("Hello back!")
    result = converse("You are helpful.", [{"role": "user", "content": [{"text": "Hi"}]}])
    assert result == "Hello back!"
    mock_client.converse.assert_called_once()


@patch("services.bedrock_client._client")
def test_converse_passes_system_prompt(mock_client):
    mock_client.converse.return_value = _mock_response()
    converse("My system prompt", [{"role": "user", "content": [{"text": "Hi"}]}])

    call_kwargs = mock_client.converse.call_args[1]
    assert call_kwargs["system"] == [{"text": "My system prompt"}]


@patch("services.bedrock_client._client")
def test_converse_returns_fallback_on_error(mock_client):
    mock_client.converse.side_effect = Exception("Bedrock down")
    result = converse("system", [{"role": "user", "content": [{"text": "Hi"}]}])
    assert result == FALLBACK_MESSAGE


# --- No tools when user_id is None ---

@patch("services.bedrock_client._client")
def test_converse_no_tool_config_when_user_id_none(mock_client):
    mock_client.converse.return_value = _mock_response()
    converse("system", [{"role": "user", "content": [{"text": "Hi"}]}], user_id=None)

    call_kwargs = mock_client.converse.call_args[1]
    assert "toolConfig" not in call_kwargs


@patch("services.bedrock_client._client")
def test_converse_includes_tool_config_when_user_id_provided(mock_client):
    mock_client.converse.return_value = _mock_response()
    converse("system", [{"role": "user", "content": [{"text": "Hi"}]}], user_id="tg:123")

    call_kwargs = mock_client.converse.call_args[1]
    assert "toolConfig" in call_kwargs
    assert "tools" in call_kwargs["toolConfig"]


# --- Agentic loop: single tool round ---

@patch("tools.tool_executor.execute_tool")
@patch("services.bedrock_client._client")
def test_converse_single_tool_round(mock_client, mock_execute):
    mock_client.converse.side_effect = [
        _mock_tool_use_response(),
        _mock_response("Done! I saved your grocery list."),
    ]
    mock_execute.return_value = {"status": "saved", "name": "groceries", "item_count": 1}

    result = converse("system", [{"role": "user", "content": [{"text": "Save groceries: milk"}]}], user_id="tg:123")

    assert result == "Done! I saved your grocery list."
    assert mock_client.converse.call_count == 2
    mock_execute.assert_called_once_with("save_list", {"name": "groceries", "items": ["milk"]}, "tg:123")


# --- Agentic loop: multi-round ---

@patch("tools.tool_executor.execute_tool")
@patch("services.bedrock_client._client")
def test_converse_multi_round_tools(mock_client, mock_execute):
    mock_client.converse.side_effect = [
        _mock_tool_use_response(tool_use_id="t1", tool_name="save_list", tool_input={"name": "groceries", "items": ["milk"]}),
        _mock_tool_use_response(tool_use_id="t2", tool_name="get_list", tool_input={"name": "groceries"}),
        _mock_response("Here's your list: milk"),
    ]
    mock_execute.side_effect = [
        {"status": "saved", "name": "groceries", "item_count": 1},
        {"name": "groceries", "items": ["milk"]},
    ]

    result = converse("system", [{"role": "user", "content": [{"text": "test"}]}], user_id="tg:123")

    assert result == "Here's your list: milk"
    assert mock_client.converse.call_count == 3
    assert mock_execute.call_count == 2


# --- Max iterations safety ---

@patch("tools.tool_executor.execute_tool")
@patch("services.bedrock_client._client")
def test_converse_max_iterations(mock_client, mock_execute):
    """Should stop after MAX_TOOL_ROUNDS and return whatever text is available."""
    # Always return tool_use — should hit the safety limit
    mock_client.converse.return_value = _mock_tool_use_response()
    mock_execute.return_value = {"status": "ok"}

    result = converse("system", [{"role": "user", "content": [{"text": "test"}]}], user_id="tg:123")

    # Should have called converse MAX_TOOL_ROUNDS + 1 times (initial + 5 rounds)
    from services.bedrock_client import MAX_TOOL_ROUNDS
    assert mock_client.converse.call_count == MAX_TOOL_ROUNDS + 1
    # Should still return the text from the last tool_use response
    assert "save that list" in result


# --- Tool error handling ---

@patch("tools.tool_executor.execute_tool")
@patch("services.bedrock_client._client")
def test_converse_tool_error_sent_back(mock_client, mock_execute):
    """Tool execution errors should be sent back to the model as results."""
    mock_client.converse.side_effect = [
        _mock_tool_use_response(),
        _mock_response("I couldn't find that list."),
    ]
    mock_execute.return_value = {"error": "No list found with name 'groceries'"}

    result = converse("system", [{"role": "user", "content": [{"text": "get groceries"}]}], user_id="tg:123")

    assert result == "I couldn't find that list."
    # Verify the error was sent back. The mock stores a reference to the
    # mutable messages list, so by the time we inspect it the final assistant
    # message has also been appended. The tool result is second-to-last.
    second_call_kwargs = mock_client.converse.call_args_list[1][1]
    tool_result_msg = second_call_kwargs["messages"][-2]
    assert tool_result_msg["role"] == "user"
    tool_result = tool_result_msg["content"][0]["toolResult"]
    assert tool_result["content"][0]["json"]["error"] == "No list found with name 'groceries'"


# --- _extract_text ---

def test_extract_text_simple():
    message = {"content": [{"text": "Hello"}]}
    assert _extract_text(message) == "Hello"


def test_extract_text_mixed_blocks():
    """Should extract only text blocks, skipping toolUse blocks."""
    message = {
        "content": [
            {"text": "Let me help."},
            {"toolUse": {"toolUseId": "t1", "name": "save_list", "input": {}}},
            {"text": "Here you go."},
        ]
    }
    assert _extract_text(message) == "Let me help.\nHere you go."


def test_extract_text_no_text_blocks():
    """Should return empty string when no text blocks exist."""
    message = {
        "content": [
            {"toolUse": {"toolUseId": "t1", "name": "save_list", "input": {}}},
        ]
    }
    assert _extract_text(message) == ""


def test_extract_text_empty_content():
    message = {"content": []}
    assert _extract_text(message) == ""
