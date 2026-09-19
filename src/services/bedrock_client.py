import os
import json
import logging

import boto3

logger = logging.getLogger(__name__)

_client = boto3.client("bedrock-runtime")
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6")

FALLBACK_MESSAGE = "Sorry, I'm having trouble right now. Please try again in a moment."

MAX_TOOL_ROUNDS = 5


def converse(system_prompt, messages, user_id=None):
    """Call Bedrock Converse API and return the text response.

    When user_id is provided, enables tool use with an agentic loop:
    the model can invoke tools, receive results, and iterate up to
    MAX_TOOL_ROUNDS times before returning a final text response.

    When user_id is None (e.g., reminder generation), no toolConfig
    is sent and the call is a simple single-round request.

    Args:
        system_prompt: System prompt string.
        messages: List of message dicts in Converse API format.
        user_id: Optional user identifier to enable tool use.

    Returns:
        Assistant response text string.
    """
    try:
        from tools.tool_definitions import get_tool_config
        from tools.tool_executor import execute_tool

        call_kwargs = {
            "modelId": MODEL_ID,
            "system": [{"text": system_prompt}],
            "messages": list(messages),
            "inferenceConfig": {
                "maxTokens": 1024,
                "temperature": 0.7,
            },
        }

        if user_id is not None:
            call_kwargs["toolConfig"] = get_tool_config()

        for _ in range(MAX_TOOL_ROUNDS + 1):
            response = _client.converse(**call_kwargs)
            assistant_message = response["output"]["message"]
            stop_reason = response.get("stopReason", "end_turn")

            # Append assistant message to conversation for next round
            call_kwargs["messages"].append(assistant_message)

            if stop_reason != "tool_use":
                return _extract_text(assistant_message)

            # Execute each tool_use block and build tool results
            tool_results = []
            for block in assistant_message.get("content", []):
                if "toolUse" not in block:
                    continue
                tool_use = block["toolUse"]
                tool_name = tool_use["name"]
                tool_input = tool_use["input"]
                tool_use_id = tool_use["toolUseId"]

                logger.info("Executing tool: %s (id=%s)", tool_name, tool_use_id)
                result = execute_tool(tool_name, tool_input, user_id)

                tool_results.append({
                    "toolResult": {
                        "toolUseId": tool_use_id,
                        "content": [{"json": result}],
                    }
                })

            # Send tool results back as a user message
            call_kwargs["messages"].append({
                "role": "user",
                "content": tool_results,
            })

        # Safety: if we exhaust the loop, extract whatever text we have
        logger.warning("Agentic loop hit max rounds (%d)", MAX_TOOL_ROUNDS)
        return _extract_text(assistant_message)

    except Exception:
        logger.exception("Bedrock converse call failed")
        return FALLBACK_MESSAGE


def _extract_text(message):
    """Extract text from a Bedrock Converse API message, skipping non-text blocks."""
    parts = []
    for block in message.get("content", []):
        if "text" in block:
            parts.append(block["text"])
    return "\n".join(parts) if parts else ""
