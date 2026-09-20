import os
from datetime import timedelta
from decimal import Decimal

import boto3
import pytest
from unittest.mock import patch

# Set env vars before importing
os.environ["CONVERSATIONS_TABLE"] = "test-conversations"
os.environ["USER_DATA_TABLE"] = "test-user-data"
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"

from moto import mock_aws
from tools.tool_executor import execute_tool
from services.dynamo_client import get_user_data, put_user_data
from utils.clock import DAYS_OF_WEEK, EASTERN, now_eastern, parse_eastern, parse_utc


@pytest.fixture
def dynamodb_tables():
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")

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

        with patch("services.dynamo_client._dynamodb", dynamodb):
            yield dynamodb


USER_ID = "tg:123456"
OTHER_USER_ID = "tg:999999"


# --- save_list ---

def test_save_list(dynamodb_tables):
    result = execute_tool("save_list", {"name": "Groceries", "items": ["milk", "eggs"]}, USER_ID)
    assert result["status"] == "saved"
    assert result["name"] == "groceries"
    assert result["item_count"] == 2

    item = get_user_data(USER_ID, "list#groceries")
    assert item["items"] == ["milk", "eggs"]


def test_save_list_overwrites(dynamodb_tables):
    execute_tool("save_list", {"name": "groceries", "items": ["milk"]}, USER_ID)
    execute_tool("save_list", {"name": "groceries", "items": ["bread", "butter"]}, USER_ID)

    item = get_user_data(USER_ID, "list#groceries")
    assert item["items"] == ["bread", "butter"]


# --- get_list ---

def test_get_list(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["milk", "eggs"])
    result = execute_tool("get_list", {"name": "groceries"}, USER_ID)
    assert result["items"] == ["milk", "eggs"]


def test_get_list_not_found(dynamodb_tables):
    result = execute_tool("get_list", {"name": "nonexistent"}, USER_ID)
    assert "error" in result


# --- delete_list ---

def test_delete_list(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["milk"])
    result = execute_tool("delete_list", {"name": "groceries"}, USER_ID)
    assert result["status"] == "deleted"

    item = get_user_data(USER_ID, "list#groceries")
    assert item is None


# --- list_lists ---

def test_list_lists(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["milk", "eggs"])
    put_user_data(USER_ID, "list#workout", items=["squats"])
    put_user_data(USER_ID, "profile", name="Sam")  # should be ignored

    result = execute_tool("list_lists", {}, USER_ID)
    assert result["count"] == 2
    names = {l["name"]: l["item_count"] for l in result["lists"]}
    assert names == {"groceries": 2, "workout": 1}


# --- add_to_list ---

def test_add_to_list_appends(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["milk"])
    result = execute_tool("add_to_list", {"name": "groceries", "items": ["eggs", "bread"]}, USER_ID)
    assert result["items"] == ["milk", "eggs", "bread"]

    item = get_user_data(USER_ID, "list#groceries")
    assert item["items"] == ["milk", "eggs", "bread"]


def test_add_to_list_creates_when_missing(dynamodb_tables):
    result = execute_tool("add_to_list", {"name": "new", "items": ["a"]}, USER_ID)
    assert result["items"] == ["a"]


def test_add_to_list_dedupes(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["Milk"])
    result = execute_tool("add_to_list", {"name": "groceries", "items": ["milk", "eggs"]}, USER_ID)
    assert result["items"] == ["Milk", "eggs"]


# --- remove_from_list ---

def test_remove_from_list(dynamodb_tables):
    put_user_data(USER_ID, "list#groceries", items=["milk", "eggs", "bread"])
    result = execute_tool("remove_from_list", {"name": "groceries", "items": ["Eggs"]}, USER_ID)
    assert result["items"] == ["milk", "bread"]


def test_remove_from_list_not_found(dynamodb_tables):
    result = execute_tool("remove_from_list", {"name": "nope", "items": ["x"]}, USER_ID)
    assert "error" in result


# --- notes ---

def test_save_and_get_note(dynamodb_tables):
    saved = execute_tool("save_note", {"text": "PR is 225lb deadlift", "topic": "Lifting"}, USER_ID)
    assert saved["status"] == "saved"
    assert saved["topic"] == "lifting"

    result = execute_tool("get_notes", {"topic": "lifting"}, USER_ID)
    assert result["count"] == 1
    assert result["notes"][0]["text"] == "PR is 225lb deadlift"


def test_get_notes_keyword_query(dynamodb_tables):
    execute_tool("save_note", {"text": "run 3x a week", "topic": "marathon"}, USER_ID)
    execute_tool("save_note", {"text": "eat more protein", "topic": "diet"}, USER_ID)

    result = execute_tool("get_notes", {"query": "protein"}, USER_ID)
    assert result["count"] == 1
    assert "protein" in result["notes"][0]["text"]


def test_save_note_defaults_topic(dynamodb_tables):
    saved = execute_tool("save_note", {"text": "random fact"}, USER_ID)
    assert saved["topic"] == "general"


def test_delete_note(dynamodb_tables):
    saved = execute_tool("save_note", {"text": "temp", "topic": "x"}, USER_ID)
    execute_tool("delete_note", {"note_id": saved["note_id"]}, USER_ID)
    result = execute_tool("get_notes", {}, USER_ID)
    assert result["count"] == 0


# --- get_overview ---

def test_get_overview(dynamodb_tables):
    put_user_data(USER_ID, "profile", name="Sam", goals="Run a marathon")
    put_user_data(USER_ID, "list#groceries", items=["milk"])
    execute_tool("save_note", {"text": "long run Sundays", "topic": "marathon"}, USER_ID)
    put_user_data(USER_ID, "reminder#abc", active="true", description="Hydrate", interval_hours=24)
    put_user_data(USER_ID, "reminder#old", active="false", description="Inactive")

    result = execute_tool("get_overview", {}, USER_ID)
    assert result["profile"]["name"] == "Sam"
    assert result["profile"]["goals"] == "Run a marathon"
    assert len(result["lists"]) == 1 and result["lists"][0]["name"] == "groceries"
    assert len(result["notes"]) == 1 and result["notes"][0]["topic"] == "marathon"
    assert len(result["reminders"]) == 1
    reminder = result["reminders"][0]
    assert reminder["description"] == "Hydrate"
    # Same view as list_reminders, so the overview can identify a reminder.
    assert reminder["reminder_id"] == "abc"
    assert reminder["schedule"] == "every 24 hours"
    assert reminder["next_fire_local"].endswith("US Eastern")


# --- update_profile ---

def test_update_profile(dynamodb_tables):
    result = execute_tool("update_profile", {"name": "Sam", "goals": "Get fit"}, USER_ID)
    assert result["status"] == "updated"
    assert set(result["fields"]) == {"name", "goals"}

    item = get_user_data(USER_ID, "profile")
    assert item["name"] == "Sam"
    assert item["goals"] == "Get fit"


def test_update_profile_partial(dynamodb_tables):
    """Should update only provided fields, preserving existing ones."""
    put_user_data(USER_ID, "profile", name="Sam", goals="Get fit")
    execute_tool("update_profile", {"preferences": "vegetarian"}, USER_ID)

    item = get_user_data(USER_ID, "profile")
    assert item["name"] == "Sam"
    assert item["preferences"] == "vegetarian"


def test_update_profile_empty(dynamodb_tables):
    result = execute_tool("update_profile", {}, USER_ID)
    assert "error" in result


# --- rename_list ---

def test_rename_list(dynamodb_tables):
    put_user_data(USER_ID, "list#old", items=["a", "b"])
    result = execute_tool("rename_list", {"old_name": "Old", "new_name": "New"}, USER_ID)
    assert result["status"] == "renamed"
    assert get_user_data(USER_ID, "list#old") is None
    assert get_user_data(USER_ID, "list#new")["items"] == ["a", "b"]


def test_rename_list_missing(dynamodb_tables):
    result = execute_tool("rename_list", {"old_name": "nope", "new_name": "x"}, USER_ID)
    assert "error" in result


# --- tasks ---

def test_add_task(dynamodb_tables):
    result = execute_tool(
        "add_task",
        {"description": "Train RVC model", "due": "2026-06-26", "priority": "high", "topic": "orimni"},
        USER_ID,
    )
    assert result["status"] == "created"
    item = get_user_data(USER_ID, f"task#{result['task_id']}")
    assert item["status"] == "open"
    assert item["due"] == "2026-06-26"
    assert item["priority"] == "high"


def test_add_task_defaults(dynamodb_tables):
    result = execute_tool("add_task", {"description": "Something"}, USER_ID)
    item = get_user_data(USER_ID, f"task#{result['task_id']}")
    assert item["priority"] == "normal"
    assert item["due"] == ""


def test_list_tasks_excludes_done_by_default(dynamodb_tables):
    execute_tool("add_task", {"description": "Open one"}, USER_ID)
    done = execute_tool("add_task", {"description": "Done one"}, USER_ID)
    execute_tool("complete_task", {"description": "Done one"}, USER_ID)

    open_only = execute_tool("list_tasks", {}, USER_ID)
    assert open_only["count"] == 1
    assert open_only["tasks"][0]["description"] == "Open one"

    with_done = execute_tool("list_tasks", {"include_done": True}, USER_ID)
    assert with_done["count"] == 2


def test_complete_task_keeps_history(dynamodb_tables):
    created = execute_tool("add_task", {"description": "Finish kit"}, USER_ID)
    result = execute_tool("complete_task", {"description": "Finish kit"}, USER_ID)
    assert result["status"] == "completed"
    item = get_user_data(USER_ID, f"task#{created['task_id']}")
    assert item["status"] == "done"
    assert "completed_at" in item


def test_complete_task_not_found(dynamodb_tables):
    result = execute_tool("complete_task", {"description": "ghost"}, USER_ID)
    assert "error" in result


def test_complete_task_by_task_id(dynamodb_tables):
    created = execute_tool("add_task", {"description": "Finish kit"}, USER_ID)
    result = execute_tool("complete_task", {"task_id": created["task_id"]}, USER_ID)
    assert result["status"] == "completed"
    assert result["task_id"] == created["task_id"]
    assert result["description"] == "Finish kit"


def test_complete_task_unknown_task_id(dynamodb_tables):
    result = execute_tool("complete_task", {"task_id": "nope1234"}, USER_ID)
    assert "no task with id" in result["error"].lower()


def test_complete_task_already_done_by_task_id(dynamodb_tables):
    created = execute_tool("add_task", {"description": "Finish kit"}, USER_ID)
    execute_tool("complete_task", {"task_id": created["task_id"]}, USER_ID)
    result = execute_tool("complete_task", {"task_id": created["task_id"]}, USER_ID)
    assert "already done" in result["error"]


def test_complete_task_already_done_by_description(dynamodb_tables):
    execute_tool("add_task", {"description": "Finish kit"}, USER_ID)
    execute_tool("complete_task", {"description": "Finish kit"}, USER_ID)
    result = execute_tool("complete_task", {"description": "Finish kit"}, USER_ID)
    assert "already done" in result["error"]


def test_complete_task_exact_match_wins_over_substring(dynamodb_tables):
    exact = execute_tool("add_task", {"description": "Run"}, USER_ID)
    execute_tool("add_task", {"description": "Run the RVC training job"}, USER_ID)
    result = execute_tool("complete_task", {"description": "run"}, USER_ID)
    assert result["task_id"] == exact["task_id"]


def test_complete_task_unique_substring(dynamodb_tables):
    created = execute_tool("add_task", {"description": "Train the RVC model"}, USER_ID)
    execute_tool("add_task", {"description": "Buy groceries"}, USER_ID)
    result = execute_tool("complete_task", {"description": "rvc model"}, USER_ID)
    assert result["status"] == "completed"
    assert result["task_id"] == created["task_id"]


def test_complete_task_ambiguous_substring_lists_candidates(dynamodb_tables):
    one = execute_tool("add_task", {"description": "Train the RVC model"}, USER_ID)
    two = execute_tool("add_task", {"description": "Train the vocoder"}, USER_ID)
    result = execute_tool("complete_task", {"description": "train"}, USER_ID)
    assert "error" in result
    ids = {c["task_id"] for c in result["candidates"]}
    assert ids == {one["task_id"], two["task_id"]}
    assert all(c["description"] for c in result["candidates"])
    # Nothing was completed while ambiguous.
    assert execute_tool("list_tasks", {}, USER_ID)["count"] == 2


def test_complete_task_requires_an_identifier(dynamodb_tables):
    result = execute_tool("complete_task", {}, USER_ID)
    assert "error" in result


def test_get_today_buckets(dynamodb_tables):
    put_user_data(USER_ID, "task#a", description="Overdue", due="2020-01-01", priority="normal", status="open")
    put_user_data(USER_ID, "task#b", description="Today", due="2026-06-25", priority="normal", status="open")
    put_user_data(USER_ID, "task#c", description="Future", due="2099-01-01", priority="normal", status="open")
    put_user_data(USER_ID, "task#d", description="Urgent no-date", due="", priority="high", status="open")

    import tools.tool_executor as te
    with patch.object(te, "today_eastern_str", return_value="2026-06-25"):
        result = execute_tool("get_today", {}, USER_ID)

    assert [t["description"] for t in result["overdue"]] == ["Overdue"]
    assert [t["description"] for t in result["due_today"]] == ["Today"]
    assert [t["description"] for t in result["high_priority"]] == ["Urgent no-date"]


# --- create_reminder ---

def test_create_reminder_interval(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Drink water", "interval_hours": 2},
        USER_ID,
    )
    assert result["status"] == "created"
    assert result["schedule_kind"] == "interval"
    assert result["description"] == "Drink water"
    assert result["next_fire_local"].endswith("US Eastern")

    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["active"] == "true"
    assert item["interval_hours"] == 2
    # DynamoDB rejects floats, so fractional intervals must round-trip as Decimal.
    assert isinstance(item["interval_hours"], Decimal)
    assert item["briefing"] == "false"
    assert item["next_fire_at"] == result["next_fire_at"]


def test_create_reminder_fractional_interval(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Stretch", "interval_hours": 0.5}, USER_ID
    )
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["interval_hours"] == Decimal("0.5")


def test_create_reminder_rejects_too_short_interval(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Blink", "interval_hours": 0.1}, USER_ID
    )
    assert "error" in result


def test_create_reminder_one_off(dynamodb_tables):
    future = (now_eastern() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    result = execute_tool(
        "create_reminder", {"description": "Call client", "remind_at": future}, USER_ID
    )
    assert result["schedule_kind"] == "once"
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["remind_at"] == future
    assert item["one_off"] == "true"
    # remind_at is Eastern local, so the stored UTC instant carries the offset.
    assert parse_eastern(future).isoformat() == item["next_fire_at"]


def test_create_reminder_rejects_past_remind_at(dynamodb_tables):
    past = (now_eastern() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    result = execute_tool(
        "create_reminder", {"description": "Too late", "remind_at": past}, USER_ID
    )
    assert "error" in result
    # The current Eastern time is included so Claude can correct itself.
    assert "US Eastern" in result["error"]


def test_create_reminder_rejects_bad_remind_at_format(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Nope", "remind_at": "next tuesday"}, USER_ID
    )
    assert "error" in result


def test_create_reminder_daily(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Vitamins", "daily_at": "08:00"}, USER_ID
    )
    assert result["schedule_kind"] == "daily"
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["time_of_day"] == "08:00"
    assert "days_of_week" not in item
    assert parse_utc(item["next_fire_at"]).astimezone(EASTERN).strftime("%H:%M") == "08:00"
    assert "08:00 AM US Eastern" in result["next_fire_local"]


def test_create_reminder_daily_with_days(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Gym", "daily_at": "06:30", "days_of_week": ["Mon", "wed"]},
        USER_ID,
    )
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["days_of_week"] == ["mon", "wed"]
    weekday = parse_utc(item["next_fire_at"]).astimezone(EASTERN).weekday()
    assert DAYS_OF_WEEK[weekday] in ("mon", "wed")


def test_create_reminder_rejects_unknown_day(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Gym", "daily_at": "06:30", "days_of_week": ["moonday"]},
        USER_ID,
    )
    assert "error" in result


def test_create_reminder_rejects_bad_daily_at(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Gym", "daily_at": "6am"}, USER_ID
    )
    assert "error" in result


def test_create_reminder_requires_schedule(dynamodb_tables):
    result = execute_tool("create_reminder", {"description": "vague"}, USER_ID)
    assert "error" in result


def test_create_reminder_rejects_two_schedules(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "vague", "daily_at": "08:00", "interval_hours": 6},
        USER_ID,
    )
    assert "error" in result


def test_create_reminder_briefing_flag(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Morning briefing", "daily_at": "07:00", "briefing": True},
        USER_ID,
    )
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["briefing"] == "true"


# --- list_reminders ---

def test_list_reminders(dynamodb_tables):
    put_user_data(
        USER_ID,
        "reminder#abc12345",
        active="true",
        description="Drink water",
        schedule_kind="daily",
        time_of_day="09:00",
        next_fire_at="2026-09-20T13:00:00+00:00",
    )
    put_user_data(USER_ID, "reminder#dead", active="false", description="Old one")

    result = execute_tool("list_reminders", {}, USER_ID)
    assert result["count"] == 1
    assert result["reminders"][0] == {
        "reminder_id": "abc12345",
        "description": "Drink water",
        "schedule": "daily at 09:00",
        "next_fire_local": "Sunday 2026-09-20 09:00 AM US Eastern",
        "nag": "",
        "awaiting_dismissal": False,
    }


def test_list_reminders_includes_legacy_row(dynamodb_tables):
    put_user_data(
        USER_ID, "reminder", active="true", description="Daily briefing:", interval_hours=6
    )
    result = execute_tool("list_reminders", {}, USER_ID)
    assert result["count"] == 1
    assert result["reminders"][0]["reminder_id"] == "reminder"
    assert result["reminders"][0]["schedule"] == "every 6 hours"


# --- delete_reminder ---

def test_delete_reminder_by_description(dynamodb_tables):
    put_user_data(USER_ID, "reminder#abc12345", active="true", description="Drink water")

    result = execute_tool("delete_reminder", {"description": "Drink water"}, USER_ID)
    assert result["status"] == "deleted"
    assert result["reminder_id"] == "abc12345"
    assert get_user_data(USER_ID, "reminder#abc12345")["active"] == "false"


def test_delete_reminder_by_id(dynamodb_tables):
    put_user_data(USER_ID, "reminder#abc12345", active="true", description="\U0001F4A7 Drink water")

    result = execute_tool("delete_reminder", {"reminder_id": "abc12345"}, USER_ID)
    assert result["status"] == "deleted"
    assert get_user_data(USER_ID, "reminder#abc12345")["active"] == "false"


def test_delete_reminder_by_substring(dynamodb_tables):
    put_user_data(USER_ID, "reminder#abc12345", active="true", description="\U0001F4A7 Drink water now")

    result = execute_tool("delete_reminder", {"description": "drink water"}, USER_ID)
    assert result["status"] == "deleted"


def test_delete_reminder_ambiguous_returns_candidates(dynamodb_tables):
    put_user_data(USER_ID, "reminder#aaa", active="true", description="Drink water now")
    put_user_data(USER_ID, "reminder#bbb", active="true", description="Drink water later")

    result = execute_tool("delete_reminder", {"description": "drink water"}, USER_ID)
    assert "error" in result
    assert {c["reminder_id"] for c in result["candidates"]} == {"aaa", "bbb"}
    # Nothing is deactivated when the match is ambiguous.
    assert get_user_data(USER_ID, "reminder#aaa")["active"] == "true"


def test_delete_reminder_exact_match_wins_over_substring(dynamodb_tables):
    put_user_data(USER_ID, "reminder#aaa", active="true", description="Run")
    put_user_data(USER_ID, "reminder#bbb", active="true", description="Run a marathon")

    result = execute_tool("delete_reminder", {"description": "run"}, USER_ID)
    assert result["reminder_id"] == "aaa"


def test_delete_reminder_not_found(dynamodb_tables):
    result = execute_tool("delete_reminder", {"description": "nonexistent"}, USER_ID)
    assert "error" in result


def test_delete_reminder_requires_an_argument(dynamodb_tables):
    result = execute_tool("delete_reminder", {}, USER_ID)
    assert "error" in result


# --- unknown tool ---

def test_unknown_tool(dynamodb_tables):
    result = execute_tool("unknown_tool", {}, USER_ID)
    assert "error" in result
    assert "Unknown tool" in result["error"]


# --- error handling ---

def test_tool_error_returns_error_dict(dynamodb_tables):
    """Tool execution errors should be caught and returned as error dicts."""
    # save_list with missing required field
    result = execute_tool("save_list", {"name": "test"}, USER_ID)
    assert "error" in result


# --- create_reminder: nag ---

def test_create_reminder_nag_defaults(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Take meds", "daily_at": "08:00", "nag": True},
        USER_ID,
    )
    assert result["status"] == "created"
    assert result["nag"] == "every 5 minutes until dismissed, up to 12 follow-ups"

    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["nag"] == "true"
    assert item["nag_interval_minutes"] == 5
    assert item["nag_max"] == 12
    assert item["nag_count"] == 0
    assert item["awaiting_dismissal"] == "false"


def test_create_reminder_nag_custom_settings(dynamodb_tables):
    future = (now_eastern() + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
    result = execute_tool(
        "create_reminder",
        {
            "description": "Move the car",
            "remind_at": future,
            "nag": True,
            "nag_interval_minutes": 2,
            "nag_max": 4,
        },
        USER_ID,
    )
    assert result["nag"] == "every 2 minutes until dismissed, up to 4 follow-ups"
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["nag_interval_minutes"] == 2
    assert item["nag_max"] == 4


def test_create_reminder_without_nag_has_no_nag_summary(dynamodb_tables):
    result = execute_tool(
        "create_reminder", {"description": "Vitamins", "daily_at": "08:00"}, USER_ID
    )
    assert result["nag"] == ""
    assert "nag" not in get_user_data(USER_ID, f"reminder#{result['reminder_id']}")


def test_create_reminder_rejects_nag_with_interval_hours(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Drink water", "interval_hours": 2, "nag": True},
        USER_ID,
    )
    assert "error" in result
    assert "interval_hours" in result["error"]


@pytest.mark.parametrize("minutes", [0, 121, "soon"])
def test_create_reminder_rejects_nag_interval_out_of_range(dynamodb_tables, minutes):
    result = execute_tool(
        "create_reminder",
        {"description": "Meds", "daily_at": "08:00", "nag": True,
         "nag_interval_minutes": minutes},
        USER_ID,
    )
    assert "error" in result


@pytest.mark.parametrize("maximum", [0, 31])
def test_create_reminder_rejects_nag_max_out_of_range(dynamodb_tables, maximum):
    result = execute_tool(
        "create_reminder",
        {"description": "Meds", "daily_at": "08:00", "nag": True, "nag_max": maximum},
        USER_ID,
    )
    assert "error" in result


def test_list_reminders_shows_the_nag_settings(dynamodb_tables):
    put_user_data(
        USER_ID,
        "reminder#abc12345",
        active="true",
        description="Take meds",
        schedule_kind="once",
        nag="true",
        nag_interval_minutes=5,
        nag_max=12,
        nag_count=2,
        awaiting_dismissal="true",
        next_fire_at="2026-09-20T13:00:00+00:00",
    )
    view = execute_tool("list_reminders", {}, USER_ID)["reminders"][0]
    assert view["nag"] == "every 5 minutes until dismissed, up to 12 follow-ups"
    assert view["awaiting_dismissal"] is True


# --- dismiss_reminder ---

def _nagging(data_type="reminder#abc12345", user_id=None, **attrs):
    """Store a reminder mid-nag-cycle and return its id."""
    fields = {
        "active": "true",
        "description": "Take meds",
        "schedule_kind": "once",
        "nag": "true",
        "nag_count": 2,
        "awaiting_dismissal": "true",
    }
    fields.update(attrs)
    put_user_data(user_id or USER_ID, data_type, **fields)
    return data_type.split("#", 1)[1]


def test_dismiss_one_off_deactivates_it(dynamodb_tables):
    reminder_id = _nagging()

    result = execute_tool("dismiss_reminder", {"reminder_id": reminder_id}, USER_ID)

    assert result["status"] == "dismissed"
    assert result["dismissed"] == [{"reminder_id": reminder_id, "description": "Take meds"}]
    item = get_user_data(USER_ID, "reminder#abc12345")
    assert item["active"] == "false"
    assert item["nag_count"] == 0
    assert item["awaiting_dismissal"] == "false"


def test_dismiss_daily_moves_it_to_the_next_occurrence(dynamodb_tables):
    reminder_id = _nagging(schedule_kind="daily", time_of_day="08:00")

    result = execute_tool("dismiss_reminder", {"reminder_id": reminder_id}, USER_ID)

    assert result["status"] == "dismissed"
    item = get_user_data(USER_ID, "reminder#abc12345")
    assert item["active"] == "true"
    assert parse_utc(item["next_fire_at"]).astimezone(EASTERN).strftime("%H:%M") == "08:00"
    assert parse_utc(item["next_fire_at"]) > now_eastern()
    assert item["awaiting_dismissal"] == "false"


def test_dismiss_without_an_id_dismisses_what_is_awaiting(dynamodb_tables):
    _nagging()
    put_user_data(USER_ID, "reminder#quiet", active="true", description="Not nagging")

    result = execute_tool("dismiss_reminder", {}, USER_ID)

    assert result["count"] == 1
    assert result["dismissed"][0]["reminder_id"] == "abc12345"
    # The reminder that was not waiting is untouched.
    assert get_user_data(USER_ID, "reminder#quiet")["active"] == "true"


def test_dismiss_without_an_id_dismisses_several_awaiting(dynamodb_tables):
    _nagging(data_type="reminder#aaa")
    _nagging(data_type="reminder#bbb", description="Call mum")

    result = execute_tool("dismiss_reminder", {}, USER_ID)

    assert result["count"] == 2
    assert {d["reminder_id"] for d in result["dismissed"]} == {"aaa", "bbb"}


def test_dismiss_with_nothing_awaiting_is_a_friendly_no_op(dynamodb_tables):
    result = execute_tool("dismiss_reminder", {}, USER_ID)
    assert "error" not in result
    assert result["status"] == "nothing_awaiting"
    assert result["count"] == 0


def test_dismiss_a_reminder_that_is_not_awaiting_changes_nothing(dynamodb_tables):
    put_user_data(USER_ID, "reminder#abc12345", active="true", description="Vitamins")

    result = execute_tool("dismiss_reminder", {"reminder_id": "abc12345"}, USER_ID)

    assert "error" not in result
    assert result["status"] == "not_awaiting"
    assert get_user_data(USER_ID, "reminder#abc12345")["active"] == "true"


def test_dismiss_unknown_id_is_an_error(dynamodb_tables):
    result = execute_tool("dismiss_reminder", {"reminder_id": "nope"}, USER_ID)
    assert "error" in result


def test_dismiss_never_touches_another_users_reminder(dynamodb_tables):
    _nagging(user_id=OTHER_USER_ID)

    result = execute_tool("dismiss_reminder", {"reminder_id": "abc12345"}, USER_ID)

    assert "error" in result
    assert get_user_data(OTHER_USER_ID, "reminder#abc12345")["active"] == "true"


# --- snooze_reminder ---

def test_snooze_pushes_the_reminder_out(dynamodb_tables):
    reminder_id = _nagging()

    result = execute_tool(
        "snooze_reminder", {"reminder_id": reminder_id, "minutes": 15}, USER_ID
    )

    assert result["status"] == "snoozed"
    assert result["minutes"] == 15
    item = get_user_data(USER_ID, "reminder#abc12345")
    assert item["active"] == "true"
    delay = parse_utc(item["next_fire_at"]) - now_eastern()
    assert timedelta(minutes=14) < delay <= timedelta(minutes=15)
    # The nag cycle is left exactly where it was.
    assert item["nag_count"] == 2
    assert item["awaiting_dismissal"] == "true"


def test_snooze_defaults_to_ten_minutes(dynamodb_tables):
    reminder_id = _nagging()
    result = execute_tool("snooze_reminder", {"reminder_id": reminder_id}, USER_ID)
    assert result["minutes"] == 10


def test_snooze_rearms_a_one_off_that_already_fired(dynamodb_tables):
    put_user_data(
        USER_ID,
        "reminder#abc12345",
        active="false",
        description="Call client",
        schedule_kind="once",
        next_fire_at="2026-01-01T00:00:00+00:00",
    )

    result = execute_tool("snooze_reminder", {"reminder_id": "abc12345"}, USER_ID)

    assert result["status"] == "snoozed"
    item = get_user_data(USER_ID, "reminder#abc12345")
    assert item["active"] == "true"
    assert parse_utc(item["next_fire_at"]) > now_eastern()


def test_snooze_works_on_a_plain_daily_reminder(dynamodb_tables):
    put_user_data(
        USER_ID,
        "reminder#abc12345",
        active="true",
        description="Vitamins",
        schedule_kind="daily",
        time_of_day="08:00",
    )

    result = execute_tool("snooze_reminder", {"reminder_id": "abc12345"}, USER_ID)

    assert result["status"] == "snoozed"
    item = get_user_data(USER_ID, "reminder#abc12345")
    # The schedule attributes stay, so the send after the snooze goes back to daily.
    assert item["time_of_day"] == "08:00"
    assert parse_utc(item["next_fire_at"]) > now_eastern()


def test_snooze_without_an_id_snoozes_what_is_awaiting(dynamodb_tables):
    _nagging()
    result = execute_tool("snooze_reminder", {}, USER_ID)
    assert result["count"] == 1
    assert result["snoozed"][0]["reminder_id"] == "abc12345"


def test_snooze_without_an_id_and_nothing_awaiting_asks_which_one(dynamodb_tables):
    result = execute_tool("snooze_reminder", {}, USER_ID)
    assert "error" in result
    assert "which reminder" in result["error"].lower()


@pytest.mark.parametrize("minutes", [0, 721, "later"])
def test_snooze_rejects_minutes_out_of_range(dynamodb_tables, minutes):
    reminder_id = _nagging()
    result = execute_tool(
        "snooze_reminder", {"reminder_id": reminder_id, "minutes": minutes}, USER_ID
    )
    assert "error" in result


def test_snooze_never_touches_another_users_reminder(dynamodb_tables):
    _nagging(user_id=OTHER_USER_ID)

    result = execute_tool("snooze_reminder", {"reminder_id": "abc12345"}, USER_ID)

    assert "error" in result
    assert "next_fire_at" not in get_user_data(OTHER_USER_ID, "reminder#abc12345")


# --- pending_dismissal_reminders ---

def test_pending_dismissal_reminders_lists_only_what_is_awaiting(dynamodb_tables):
    from tools.tool_executor import pending_dismissal_reminders

    _nagging()
    put_user_data(USER_ID, "reminder#quiet", active="true", description="Not nagging")

    pending = pending_dismissal_reminders(USER_ID)

    assert [p["reminder_id"] for p in pending] == ["abc12345"]
    assert pending[0]["description"] == "Take meds"
