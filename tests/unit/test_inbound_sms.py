import json
from unittest.mock import patch, MagicMock

from handlers.inbound_sms import lambda_handler


def _make_sns_event(phone="+15551234567", body="Hello"):
    return {
        "Records": [
            {
                "Sns": {
                    "Message": json.dumps(
                        {
                            "originationNumber": phone,
                            "messageBody": body,
                            "inboundMessageId": "msg-001",
                        }
                    )
                }
            }
        ]
    }


@patch("handlers.inbound_sms.send_sms")
@patch("handlers.inbound_sms.converse", return_value="Hey! I can help with that.")
@patch("handlers.inbound_sms.get_user_profile", return_value=None)
@patch(
    "handlers.inbound_sms.get_conversation_history",
    return_value=[{"role": "user", "content": [{"text": "Hello"}]}],
)
@patch("handlers.inbound_sms.save_message")
def test_handler_full_flow(
    mock_save, mock_history, mock_profile, mock_converse, mock_sms
):
    event = _make_sns_event(phone="+15559999999", body="Hello")
    result = lambda_handler(event, None)

    assert result["statusCode"] == 200

    # Should save user message and assistant reply
    assert mock_save.call_count == 2
    mock_save.assert_any_call("+15559999999", "user", "Hello")
    mock_save.assert_any_call(
        "+15559999999", "assistant", "Hey! I can help with that."
    )

    # Should send SMS reply
    mock_sms.assert_called_once_with("+15559999999", "Hey! I can help with that.")

    # Should call Bedrock with user_id
    mock_converse.assert_called_once()
    call_kwargs = mock_converse.call_args
    assert call_kwargs[1]["user_id"] == "+15559999999"
