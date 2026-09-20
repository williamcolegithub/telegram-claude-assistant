import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from handlers.registration_status import lambda_handler

MODULE = "handlers.registration_status"
EVENT_FILE = Path(__file__).parent.parent / "events" / "registration_status_change.json"


def _event(status="REVIEWING", version=1):
    event = json.loads(EVENT_FILE.read_text())
    details = event["detail"]["registrationDetails"]
    details["currentStatus"] = status
    details["registrationVersionNumber"] = version
    return event


def _owners(value="111222333"):
    return patch.dict(os.environ, {"TELEGRAM_ALLOWED_CHAT_IDS": value}, clear=False)


@patch(f"{MODULE}.send_telegram_message")
def test_status_change_is_sent_to_the_owner(mock_send):
    with _owners():
        result = lambda_handler(_event("REVIEWING", version=6), None)

    assert result == {"statusCode": 200, "status": "REVIEWING", "notified": 1}
    chat_id, text = mock_send.call_args[0]
    assert chat_id == "111222333"
    assert "Status: REVIEWING" in text
    assert "The carriers are reviewing it." in text
    assert "US_TOLL_FREE_REGISTRATION, version 6" in text


@patch(f"{MODULE}.send_telegram_message")
def test_every_owner_on_the_allow_list_is_notified(mock_send):
    with _owners("111, 222 ,333"):
        result = lambda_handler(_event("COMPLETE"), None)

    assert result["notified"] == 3
    assert [call[0][0] for call in mock_send.call_args_list] == ["111", "222", "333"]


@patch(f"{MODULE}.boto3.client")
@patch(f"{MODULE}.send_telegram_message")
def test_denial_includes_the_reviewers_reasons(mock_send, mock_client):
    sms = MagicMock()
    sms.describe_registration_versions.return_value = {
        "RegistrationVersions": [{
            "DeniedReasons": [
                {"Reason": "Incomplete Opt-in Example", "LongDescription": "Provide complete screenshots."},
                {"Reason": "Registration Denied"},
            ]
        }]
    }
    mock_client.return_value = sms

    with _owners():
        lambda_handler(_event("REQUIRES_UPDATES", version=6), None)

    text = mock_send.call_args[0][1]
    assert "Denied." in text
    assert "- Incomplete Opt-in Example: Provide complete screenshots." in text
    assert "- Registration Denied" in text
    sms.describe_registration_versions.assert_called_once_with(
        RegistrationId="registration-30a16a8b7cec478a8e37febbb9005348", VersionNumbers=[6]
    )


@patch(f"{MODULE}.boto3.client", side_effect=RuntimeError("no access"))
@patch(f"{MODULE}.send_telegram_message")
def test_denial_is_still_sent_when_the_reasons_cannot_be_read(mock_send, mock_client):
    with _owners():
        result = lambda_handler(_event("REQUIRES_UPDATES"), None)

    assert result["notified"] == 1
    assert "Status: REQUIRES_UPDATES" in mock_send.call_args[0][1]
    assert "Reasons:" not in mock_send.call_args[0][1]


@patch(f"{MODULE}.boto3.client")
@patch(f"{MODULE}.send_telegram_message")
def test_reasons_are_only_looked_up_for_a_denial(mock_send, mock_client):
    with _owners():
        lambda_handler(_event("COMPLETE"), None)

    mock_client.assert_not_called()


@patch(f"{MODULE}.send_telegram_message", side_effect=RuntimeError("telegram down"))
def test_a_failed_send_does_not_raise(mock_send):
    with _owners():
        result = lambda_handler(_event("COMPLETE"), None)

    assert result["notified"] == 0


@patch(f"{MODULE}.send_telegram_message")
def test_nobody_to_notify_without_an_allow_list(mock_send):
    with _owners(""):
        result = lambda_handler(_event("COMPLETE"), None)

    assert result["notified"] == 0
    mock_send.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
def test_unknown_status_and_empty_event_do_not_crash(mock_send):
    with _owners():
        assert lambda_handler(_event("SOMETHING_NEW"), None)["status"] == "SOMETHING_NEW"
        assert lambda_handler({}, None)["status"] == "UNKNOWN"
