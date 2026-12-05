import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from handlers.health import alarm_handler, heartbeat_check_handler, heartbeat_handler

MODULE = "handlers.health"
NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
SECRET = "example-secret"


def _env(**extra):
    values = {"TELEGRAM_ALLOWED_CHAT_IDS": "111222333", "HEARTBEAT_SECRET": SECRET}
    values.update(extra)
    return patch.dict(os.environ, values, clear=False)


def _sns(*alarms):
    return {"Records": [{"Sns": {"Message": a if isinstance(a, str) else json.dumps(a)}} for a in alarms]}


def _alarm(new, old, reason="Threshold Crossed: 1 datapoint [2.0] was >= 1.0"):
    return {
        "AlarmName": "example-alarm",
        "NewStateValue": new,
        "OldStateValue": old,
        "NewStateReason": reason,
        "Trigger": {"Dimensions": [{"name": "FunctionName", "value": "sms-assistant-release-watch-dev"}]},
    }


# --- Alarms ---


@patch(f"{MODULE}.send_telegram_message")
def test_alarm_texts_the_owner(mock_send):
    with _env():
        result = alarm_handler(_sns(_alarm("ALARM", "OK")), None)
    assert result["notified"] == 1
    chat_id, text = mock_send.call_args[0]
    assert chat_id == "111222333"
    assert text.startswith("ALARM: release-watch is failing.")
    assert "Threshold Crossed" in text


@patch(f"{MODULE}.send_telegram_message")
def test_long_alarm_reason_is_trimmed(mock_send):
    with _env():
        alarm_handler(_sns(_alarm("ALARM", "OK", reason="x" * 5000)), None)
    assert len(mock_send.call_args[0][1]) < 400


@patch(f"{MODULE}.send_telegram_message")
def test_ok_after_alarm_says_back_to_normal(mock_send):
    with _env():
        alarm_handler(_sns(_alarm("OK", "ALARM")), None)
    assert mock_send.call_args[0][1] == "Back to normal: release-watch."


@patch(f"{MODULE}.send_telegram_message")
def test_other_state_changes_are_ignored(mock_send):
    with _env():
        result = alarm_handler(
            _sns(_alarm("INSUFFICIENT_DATA", "OK"), _alarm("OK", "INSUFFICIENT_DATA")), None
        )
    assert result["notified"] == 0
    mock_send.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
def test_malformed_alarm_message_is_skipped(mock_send):
    with _env():
        result = alarm_handler(_sns("not json", {"no": "state"}, _alarm("ALARM", "OK")), None)
    assert result["notified"] == 1
    assert mock_send.call_count == 1


@patch(f"{MODULE}.send_telegram_message", side_effect=RuntimeError("down"))
def test_failed_alarm_send_does_not_raise(mock_send):
    with _env():
        result = alarm_handler(_sns(_alarm("ALARM", "OK")), None)
    assert result["notified"] == 0


# --- Heartbeat ---


def _beat(name="my-mac", secret=SECRET):
    headers = {"x-heartbeat-secret": secret} if secret is not None else {}
    return {"headers": headers, "pathParameters": {"name": name}}


@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
def test_heartbeat_rejects_missing_or_wrong_secret(mock_get, mock_put):
    with _env():
        assert heartbeat_handler(_beat(secret=None), None)["statusCode"] == 403
        assert heartbeat_handler(_beat(secret="wrong"), None)["statusCode"] == 403
    mock_put.assert_not_called()


@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
def test_heartbeat_fails_closed_without_configured_secret(mock_get, mock_put):
    with _env(HEARTBEAT_SECRET=""):
        assert heartbeat_handler(_beat(), None)["statusCode"] == 403
    mock_put.assert_not_called()


@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
def test_heartbeat_rejects_bad_name(mock_get, mock_put):
    with _env():
        for name in ("My-Mac", "", "a" * 41, "bad/name", None):
            event = _beat(name=name)
            assert heartbeat_handler(event, None)["statusCode"] == 400
    mock_put.assert_not_called()


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
def test_heartbeat_stores_the_row(mock_get, mock_put, mock_send, _now):
    with _env():
        result = heartbeat_handler(_beat(), None)
    assert result == {"statusCode": 200, "body": "ok"}
    mock_put.assert_called_once_with(
        "heartbeat#my-mac", "heartbeat",
        last_seen=NOW.isoformat(), active="true", down_alerted=False,
    )
    mock_send.assert_not_called()


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
def test_heartbeat_after_alert_says_checking_in_again(mock_get, mock_put, mock_send, _now):
    mock_get.return_value = {
        "last_seen": (NOW - timedelta(hours=3, minutes=10)).isoformat(),
        "down_alerted": True,
    }
    with _env():
        heartbeat_handler(_beat(), None)
    text = mock_send.call_args[0][1]
    assert "my-mac is checking in again." in text
    assert "It was quiet for 3 hours 10 minutes." in text
    assert mock_put.call_args.kwargs["down_alerted"] is False


# --- Heartbeat check ---


def _row(minutes_ago, down_alerted=False, name="my-mac"):
    return {
        "phone_number": f"heartbeat#{name}",
        "data_type": "heartbeat",
        "active": "true",
        "last_seen": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
        "down_alerted": down_alerted,
    }


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.update_user_data")
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.get_heartbeats")
def test_check_texts_once_for_a_quiet_machine(mock_rows, mock_send, mock_update, _now):
    mock_rows.return_value = [_row(90), _row(10, name="fresh")]
    with _env():
        result = heartbeat_check_handler({}, None)
    assert result["alerted"] == 1
    text = mock_send.call_args[0][1]
    assert text.startswith("my-mac has not checked in for 1 hour 30 minutes.")
    assert "scripts on it are not running" in text
    mock_update.assert_called_once_with("heartbeat#my-mac", "heartbeat", down_alerted=True)


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.update_user_data")
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.get_heartbeats")
def test_check_does_not_text_twice(mock_rows, mock_send, mock_update, _now):
    mock_rows.return_value = [_row(600, down_alerted=True)]
    with _env():
        heartbeat_check_handler({}, None)
    mock_send.assert_not_called()
    mock_update.assert_not_called()


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.update_user_data")
@patch(f"{MODULE}.send_telegram_message", side_effect=RuntimeError("down"))
@patch(f"{MODULE}.get_heartbeats")
def test_check_retries_after_failed_send(mock_rows, mock_send, mock_update, _now):
    mock_rows.return_value = [_row(90)]
    with _env():
        result = heartbeat_check_handler({}, None)
    assert result["alerted"] == 0
    mock_update.assert_not_called()


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.update_user_data")
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.get_heartbeats")
def test_check_respects_quiet_minutes_setting(mock_rows, mock_send, mock_update, _now):
    mock_rows.return_value = [_row(90)]
    with _env(HEARTBEAT_QUIET_MINUTES="120"):
        heartbeat_check_handler({}, None)
    mock_send.assert_not_called()


@patch(f"{MODULE}.now_utc", return_value=NOW)
@patch(f"{MODULE}.update_user_data")
@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.get_heartbeats")
def test_check_skips_bad_rows(mock_rows, mock_send, mock_update, _now):
    bad = _row(90, name="bad")
    bad["last_seen"] = "not a time"
    missing = _row(90, name="missing")
    del missing["last_seen"]
    mock_rows.return_value = [bad, missing, _row(90)]
    with _env():
        result = heartbeat_check_handler({}, None)
    assert result["alerted"] == 1
    assert mock_send.call_count == 1
