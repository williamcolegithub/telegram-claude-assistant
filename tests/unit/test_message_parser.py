import json
import pytest
from utils.message_parser import parse_sns_sms_event


def _make_event(origination="+15551234567", body="Hello", msg_id="msg-001"):
    return {
        "Records": [
            {
                "Sns": {
                    "Message": json.dumps(
                        {
                            "originationNumber": origination,
                            "messageBody": body,
                            "inboundMessageId": msg_id,
                        }
                    )
                }
            }
        ]
    }


def test_parse_extracts_fields():
    event = _make_event(origination="+15559999999", body="Hi there", msg_id="abc-123")
    result = parse_sns_sms_event(event)

    assert result["origination_number"] == "+15559999999"
    assert result["message_body"] == "Hi there"
    assert result["message_id"] == "abc-123"


def test_parse_missing_message_id():
    event = {
        "Records": [
            {
                "Sns": {
                    "Message": json.dumps(
                        {
                            "originationNumber": "+15551111111",
                            "messageBody": "Test",
                        }
                    )
                }
            }
        ]
    }
    result = parse_sns_sms_event(event)
    assert result["message_id"] == ""
