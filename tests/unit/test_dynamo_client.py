import os
import boto3
import pytest
from unittest.mock import patch

# Set env vars before importing the module
os.environ["CONVERSATIONS_TABLE"] = "test-conversations"
os.environ["USER_DATA_TABLE"] = "test-user-data"
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"

import moto
from moto import mock_aws
from services.dynamo_client import (
    save_message,
    get_conversation_history,
    get_user_profile,
    get_active_reminders,
    get_heartbeats,
    claim_reminder,
    update_reminder_last_sent,
    put_user_data,
    get_user_data,
    delete_user_data,
    update_user_data,
    TTL_DAYS,
    DEFAULT_HISTORY_LIMIT,
)


@pytest.fixture
def dynamodb_tables():
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")

        # Create conversations table
        dynamodb.create_table(
            TableName="test-conversations",
            KeySchema=[
                {"AttributeName": "phone_number", "KeyType": "HASH"},
                {"AttributeName": "timestamp", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "phone_number", "AttributeType": "S"},
                {"AttributeName": "timestamp", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )

        # Create user-data table with GSI
        dynamodb.create_table(
            TableName="test-user-data",
            KeySchema=[
                {"AttributeName": "phone_number", "KeyType": "HASH"},
                {"AttributeName": "data_type", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "phone_number", "AttributeType": "S"},
                {"AttributeName": "data_type", "AttributeType": "S"},
                {"AttributeName": "active", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "ActiveRemindersIndex",
                    "KeySchema": [
                        {"AttributeName": "data_type", "KeyType": "HASH"},
                        {"AttributeName": "active", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )

        # Re-patch the dynamodb resource so the module uses mocked tables
        with patch("services.dynamo_client._dynamodb", dynamodb):
            yield dynamodb


def test_save_and_get_conversation(dynamodb_tables):
    save_message("+15551234567", "user", "Hello")
    save_message("+15551234567", "assistant", "Hi there!")

    history = get_conversation_history("+15551234567", limit=10)

    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[0]["content"][0]["text"] == "Hello"
    assert history[1]["role"] == "assistant"
    assert history[1]["content"][0]["text"] == "Hi there!"


def test_get_user_profile_exists(dynamodb_tables):
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(
        Item={
            "phone_number": "+15551234567",
            "data_type": "profile",
            "name": "Sam",
            "goals": "Get fit",
        }
    )

    profile = get_user_profile("+15551234567")
    assert profile["name"] == "Sam"
    assert profile["goals"] == "Get fit"


def test_get_user_profile_not_found(dynamodb_tables):
    profile = get_user_profile("+15559999999")
    assert profile is None


def test_get_active_reminders(dynamodb_tables):
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(
        Item={
            "phone_number": "+15551234567",
            "data_type": "reminder",
            "active": "true",
            "description": "Drink water",
        }
    )
    table.put_item(
        Item={
            "phone_number": "+15559999999",
            "data_type": "reminder",
            "active": "false",
            "description": "Inactive reminder",
        }
    )

    reminders = get_active_reminders()
    assert len(reminders) == 1
    assert reminders[0]["description"] == "Drink water"


def test_update_reminder_last_sent(dynamodb_tables):
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(
        Item={
            "phone_number": "+15551234567",
            "data_type": "reminder",
            "active": "true",
        }
    )

    update_reminder_last_sent("+15551234567", "reminder")

    item = table.get_item(
        Key={"phone_number": "+15551234567", "data_type": "reminder"}
    )["Item"]
    assert "last_sent" in item


def test_save_and_get_conversation_telegram_user(dynamodb_tables):
    """Telegram user IDs with tg: prefix work the same as phone numbers."""
    save_message("tg:987654321", "user", "Hello from Telegram")
    save_message("tg:987654321", "assistant", "Hi there!")

    history = get_conversation_history("tg:987654321", limit=10)

    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[0]["content"][0]["text"] == "Hello from Telegram"
    assert history[1]["role"] == "assistant"


def test_get_user_profile_telegram_user(dynamodb_tables):
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(
        Item={
            "phone_number": "tg:987654321",
            "data_type": "profile",
            "name": "TelegramUser",
        }
    )

    profile = get_user_profile("tg:987654321")
    assert profile["name"] == "TelegramUser"


# --- TTL ---

def test_ttl_is_90_days():
    assert TTL_DAYS == 90


# --- Generic CRUD ---

def test_put_and_get_user_data(dynamodb_tables):
    put_user_data("+15551234567", "list#groceries", items=["milk", "eggs"])
    item = get_user_data("+15551234567", "list#groceries")
    assert item is not None
    assert item["items"] == ["milk", "eggs"]


def test_get_user_data_not_found(dynamodb_tables):
    item = get_user_data("+15551234567", "list#nonexistent")
    assert item is None


def test_delete_user_data(dynamodb_tables):
    put_user_data("+15551234567", "list#groceries", items=["milk"])
    delete_user_data("+15551234567", "list#groceries")
    item = get_user_data("+15551234567", "list#groceries")
    assert item is None


def test_update_user_data(dynamodb_tables):
    put_user_data("+15551234567", "profile", name="Sam")
    update_user_data("+15551234567", "profile", goals="Get fit")

    item = get_user_data("+15551234567", "profile")
    assert item["name"] == "Sam"
    assert item["goals"] == "Get fit"


def test_update_user_data_upsert(dynamodb_tables):
    """update_user_data should create the item if it doesn't exist."""
    update_user_data("+15551234567", "profile", name="Sam")
    item = get_user_data("+15551234567", "profile")
    assert item["name"] == "Sam"


# --- New reminder format in get_active_reminders ---

def test_get_active_reminders_new_format(dynamodb_tables):
    """get_active_reminders should find reminder#<id> items."""
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(
        Item={
            "phone_number": "+15551234567",
            "data_type": "reminder#abc12345",
            "active": "true",
            "description": "Drink water",
        }
    )
    table.put_item(
        Item={
            "phone_number": "+15559999999",
            "data_type": "reminder#def67890",
            "active": "false",
            "description": "Inactive new-format reminder",
        }
    )

    reminders = get_active_reminders()
    assert len(reminders) == 1
    assert reminders[0]["description"] == "Drink water"


def test_get_active_reminders_mixed_formats(dynamodb_tables):
    """get_active_reminders should find both old and new format reminders."""
    table = dynamodb_tables.Table("test-user-data")
    # Old format
    table.put_item(
        Item={
            "phone_number": "+15551234567",
            "data_type": "reminder",
            "active": "true",
            "description": "Old format reminder",
        }
    )
    # New format
    table.put_item(
        Item={
            "phone_number": "+15559999999",
            "data_type": "reminder#abc12345",
            "active": "true",
            "description": "New format reminder",
        }
    )

    reminders = get_active_reminders()
    assert len(reminders) == 2
    descriptions = {r["description"] for r in reminders}
    assert descriptions == {"Old format reminder", "New format reminder"}


# --- Pagination ---

def test_get_conversation_history_respects_limit(dynamodb_tables):
    """History should respect the limit parameter."""
    for i in range(10):
        save_message("+15551234567", "user" if i % 2 == 0 else "assistant", f"msg {i}")

    history = get_conversation_history("+15551234567", limit=5)
    assert len(history) == 5


def test_default_history_limit_is_50():
    """The default history limit constant should be 50."""
    assert DEFAULT_HISTORY_LIMIT == 50


def test_get_conversation_history_uses_default_limit(dynamodb_tables):
    """Calling without a limit should return at most DEFAULT_HISTORY_LIMIT messages."""
    for i in range(DEFAULT_HISTORY_LIMIT + 10):
        save_message("+15551234567", "user" if i % 2 == 0 else "assistant", f"msg {i}")

    history = get_conversation_history("+15551234567")
    assert len(history) == DEFAULT_HISTORY_LIMIT
    # Oldest first, and only the most recent messages are kept.
    assert history[-1]["content"][0]["text"] == f"msg {DEFAULT_HISTORY_LIMIT + 9}"


# --- claim_reminder ---

def test_claim_reminder_writes_new_state_when_fire_time_unchanged(dynamodb_tables):
    put_user_data(
        "+15551234567",
        "reminder#abc",
        active="true",
        next_fire_at="2026-09-19T16:00:00+00:00",
    )

    claimed = claim_reminder(
        "+15551234567",
        "reminder#abc",
        "2026-09-19T16:00:00+00:00",
        {"next_fire_at": "2026-09-19T22:00:00+00:00", "schedule_kind": "interval"},
    )

    assert claimed is True
    item = get_user_data("+15551234567", "reminder#abc")
    assert item["next_fire_at"] == "2026-09-19T22:00:00+00:00"
    assert item["schedule_kind"] == "interval"


def test_claim_reminder_fails_when_another_run_already_moved_it(dynamodb_tables):
    put_user_data(
        "+15551234567",
        "reminder#abc",
        active="true",
        next_fire_at="2026-09-19T22:00:00+00:00",
    )

    claimed = claim_reminder(
        "+15551234567",
        "reminder#abc",
        "2026-09-19T16:00:00+00:00",
        {"next_fire_at": "2026-09-19T22:00:00+00:00"},
    )

    assert claimed is False


def test_claim_reminder_one_off_cannot_be_claimed_twice(dynamodb_tables):
    # A one-off claim deactivates the row but leaves next_fire_at unchanged,
    # so an overlapping run that read the row earlier must lose on "active".
    fire_at = "2026-09-19T16:00:00+00:00"
    put_user_data("+15551234567", "reminder#abc", active="true", next_fire_at=fire_at)
    one_off_claim = {"active": "false", "next_fire_at": fire_at, "schedule_kind": "once"}

    assert claim_reminder("+15551234567", "reminder#abc", fire_at, one_off_claim) is True
    assert claim_reminder("+15551234567", "reminder#abc", fire_at, one_off_claim) is False


def test_claim_reminder_fails_when_user_deleted_it_after_the_read(dynamodb_tables):
    fire_at = "2026-09-19T16:00:00+00:00"
    put_user_data("+15551234567", "reminder#abc", active="false", next_fire_at=fire_at)

    claimed = claim_reminder(
        "+15551234567", "reminder#abc", fire_at, {"next_fire_at": "2026-09-19T22:00:00+00:00"}
    )

    assert claimed is False
    assert get_user_data("+15551234567", "reminder#abc")["next_fire_at"] == fire_at


def test_claim_reminder_migrates_a_legacy_row_without_next_fire_at(dynamodb_tables):
    put_user_data("+15551234567", "reminder", active="true", interval_hours=6)

    claimed = claim_reminder(
        "+15551234567",
        "reminder",
        None,
        {"next_fire_at": "2026-09-19T22:00:00+00:00", "briefing": "true"},
    )

    assert claimed is True
    item = get_user_data("+15551234567", "reminder")
    assert item["briefing"] == "true"


def test_claim_reminder_rejects_a_legacy_claim_once_migrated(dynamodb_tables):
    put_user_data(
        "+15551234567", "reminder", active="true", next_fire_at="2026-09-19T22:00:00+00:00"
    )

    assert claim_reminder(
        "+15551234567", "reminder", None, {"next_fire_at": "2026-09-20T04:00:00+00:00"}
    ) is False


def test_get_heartbeats(dynamodb_tables):
    table = dynamodb_tables.Table("test-user-data")
    table.put_item(Item={
        "phone_number": "heartbeat#my-mac", "data_type": "heartbeat",
        "active": "true", "last_seen": "2026-01-15T12:00:00+00:00",
    })
    table.put_item(Item={
        "phone_number": "+15551234567", "data_type": "reminder", "active": "true",
    })

    rows = get_heartbeats()
    assert [row["phone_number"] for row in rows] == ["heartbeat#my-mac"]
