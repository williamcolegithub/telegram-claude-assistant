import os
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
    assert len(result["reminders"]) == 1 and result["reminders"][0]["description"] == "Hydrate"
    # interval_hours comes back from DynamoDB as Decimal; must be a JSON-serializable native int
    assert result["reminders"][0]["interval_hours"] == 24
    assert isinstance(result["reminders"][0]["interval_hours"], int)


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

def test_create_reminder(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Drink water", "interval_hours": 2},
        USER_ID,
    )
    assert result["status"] == "created"
    assert "reminder_id" in result
    assert result["description"] == "Drink water"

    # Verify it's in DynamoDB
    data_type = f"reminder#{result['reminder_id']}"
    item = get_user_data(USER_ID, data_type)
    assert item["active"] == "true"
    assert item["description"] == "Drink water"
    assert item["interval_hours"] == 2


def test_create_reminder_one_off(dynamodb_tables):
    result = execute_tool(
        "create_reminder",
        {"description": "Call client", "remind_at": "2026-06-26T09:00"},
        USER_ID,
    )
    assert result["status"] == "created"
    item = get_user_data(USER_ID, f"reminder#{result['reminder_id']}")
    assert item["remind_at"] == "2026-06-26T09:00"
    assert item["one_off"] == "true"


def test_create_reminder_requires_schedule(dynamodb_tables):
    result = execute_tool("create_reminder", {"description": "vague"}, USER_ID)
    assert "error" in result


# --- delete_reminder ---

def test_delete_reminder(dynamodb_tables):
    put_user_data(
        USER_ID,
        "reminder#abc12345",
        active="true",
        description="Drink water",
    )

    result = execute_tool("delete_reminder", {"description": "Drink water"}, USER_ID)
    assert result["status"] == "deleted"

    item = get_user_data(USER_ID, "reminder#abc12345")
    assert item["active"] == "false"


def test_delete_reminder_not_found(dynamodb_tables):
    result = execute_tool("delete_reminder", {"description": "nonexistent"}, USER_ID)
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
