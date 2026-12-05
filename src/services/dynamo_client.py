import os
import time
import logging
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

_dynamodb = boto3.resource("dynamodb")

CONVERSATIONS_TABLE = os.environ.get("CONVERSATIONS_TABLE", "")
USER_DATA_TABLE = os.environ.get("USER_DATA_TABLE", "")

TTL_DAYS = 90

# Default number of recent messages loaded per conversation. Callers trim the
# history to roughly 8,000 tokens anyway, so reading more is wasted work.
DEFAULT_HISTORY_LIMIT = 50


def _conversations_table():
    return _dynamodb.Table(CONVERSATIONS_TABLE)


def _user_data_table():
    return _dynamodb.Table(USER_DATA_TABLE)


def save_message(user_id, role, text):
    """Save a conversation message to DynamoDB.

    Args:
        user_id: User identifier (phone number or tg:<chat_id>).
        role: "user" or "assistant".
        text: Message content.
    """
    now = datetime.now(timezone.utc)
    ttl = int(now.timestamp()) + (TTL_DAYS * 86400)

    _conversations_table().put_item(
        Item={
            "phone_number": user_id,
            "timestamp": now.isoformat(),
            "role": role,
            "text": text,
            "ttl": ttl,
        }
    )


def get_conversation_history(user_id, limit=DEFAULT_HISTORY_LIMIT):
    """Retrieve recent conversation messages for a user.

    Args:
        user_id: User identifier (phone number or tg:<chat_id>).
        limit: Maximum number of most recent messages to return.
            Defaults to DEFAULT_HISTORY_LIMIT.

    Returns list of Bedrock Converse API formatted messages, oldest first.
    Uses pagination to handle limits beyond a single DynamoDB page.
    """
    table = _conversations_table()
    items = []
    query_kwargs = {
        "KeyConditionExpression": Key("phone_number").eq(user_id),
        "ScanIndexForward": False,
        "Limit": limit,
    }

    while True:
        response = table.query(**query_kwargs)
        items.extend(response.get("Items", []))

        last_key = response.get("LastEvaluatedKey")
        if not last_key or len(items) >= limit:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    items = items[:limit]
    items.sort(key=lambda x: x["timestamp"])

    return [
        {
            "role": item["role"],
            "content": [{"text": item["text"]}],
        }
        for item in items
    ]


def get_user_profile(user_id):
    """Get the user profile from the user-data table.

    Returns the item dict or None if not found.
    """
    response = _user_data_table().get_item(
        Key={
            "phone_number": user_id,
            "data_type": "profile",
        }
    )
    return response.get("Item")


def get_active_reminders():
    """Query all active reminders via the ActiveRemindersIndex GSI.

    Handles both legacy "reminder" and new "reminder#<id>" data_type formats
    by scanning the GSI with a begins_with filter.
    """
    from boto3.dynamodb.conditions import Attr

    table = _user_data_table()
    items = []

    # Query old format: data_type = "reminder"
    response = table.query(
        IndexName="ActiveRemindersIndex",
        KeyConditionExpression=(
            Key("data_type").eq("reminder") & Key("active").eq("true")
        ),
    )
    items.extend(response.get("Items", []))

    # Scan for new format: data_type begins_with "reminder#"
    scan_kwargs = {
        "FilterExpression": (
            Attr("data_type").begins_with("reminder#") & Attr("active").eq("true")
        ),
    }
    while True:
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return items


def get_heartbeats():
    """Return every heartbeat row from the ActiveRemindersIndex index."""
    table = _user_data_table()
    items = []
    query_kwargs = {
        "IndexName": "ActiveRemindersIndex",
        "KeyConditionExpression": (
            Key("data_type").eq("heartbeat") & Key("active").eq("true")
        ),
    }
    while True:
        response = table.query(**query_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key
    return items


def update_reminder_last_sent(user_id, data_type):
    """Update the last_sent timestamp on a reminder."""
    now = datetime.now(timezone.utc).isoformat()
    _user_data_table().update_item(
        Key={
            "phone_number": user_id,
            "data_type": data_type,
        },
        UpdateExpression="SET last_sent = :ts",
        ExpressionAttributeValues={":ts": now},
    )


def claim_reminder(user_id, data_type, expected_next_fire_at, attrs):
    """Atomically take ownership of a due reminder by writing its next state.

    The write only lands if the reminder is still active and next_fire_at still
    holds the value we read (or is still absent, for a legacy row). The sender
    runs every minute, so a slow run can overlap the next one; losing the
    condition means another run already claimed this reminder, or the user
    deleted it after we read it.

    The active check matters for one-off reminders: their claim leaves
    next_fire_at unchanged, so the fire time alone cannot tell two runs apart.

    Returns True when the claim succeeded, False otherwise.
    """
    expr_parts = []
    attr_names = {}
    attr_values = {}

    for i, (key, value) in enumerate(attrs.items()):
        expr_parts.append(f"#c{i} = :c{i}")
        attr_names[f"#c{i}"] = key
        attr_values[f":c{i}"] = value

    if expected_next_fire_at:
        condition = "next_fire_at = :expected"
        attr_values[":expected"] = expected_next_fire_at
    else:
        condition = "attribute_not_exists(next_fire_at)"

    condition += " AND #active = :active"
    attr_names["#active"] = "active"
    attr_values[":active"] = "true"

    try:
        _user_data_table().update_item(
            Key={"phone_number": user_id, "data_type": data_type},
            UpdateExpression="SET " + ", ".join(expr_parts),
            ExpressionAttributeNames=attr_names,
            ExpressionAttributeValues=attr_values,
            ConditionExpression=condition,
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise

    return True


# ---------------------------------------------------------------------------
# Generic CRUD helpers for the user-data table
# ---------------------------------------------------------------------------


def put_user_data(user_id, data_type, **attrs):
    """Put an item into the user-data table.

    Args:
        user_id: Partition key (phone number or tg:<chat_id>).
        data_type: Sort key (e.g. "profile", "list#groceries", "reminder#abc123").
        **attrs: Additional attributes to store.
    """
    item = {"phone_number": user_id, "data_type": data_type, **attrs}
    _user_data_table().put_item(Item=item)


def get_user_data(user_id, data_type):
    """Get a single item from the user-data table.

    Returns the item dict or None if not found.
    """
    response = _user_data_table().get_item(
        Key={"phone_number": user_id, "data_type": data_type}
    )
    return response.get("Item")


def get_all_user_data(user_id):
    """Return every user-data item for a user (paginated query on the partition key)."""
    table = _user_data_table()
    items = []
    query_kwargs = {"KeyConditionExpression": Key("phone_number").eq(user_id)}

    while True:
        response = table.query(**query_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    return items


def query_user_data_by_prefix(user_id, prefix):
    """Return all user-data items whose data_type begins with the given prefix.

    Filtered client-side from get_all_user_data — per-user item counts are small.
    """
    return [
        item
        for item in get_all_user_data(user_id)
        if item.get("data_type", "").startswith(prefix)
    ]


def delete_user_data(user_id, data_type):
    """Delete an item from the user-data table."""
    _user_data_table().delete_item(
        Key={"phone_number": user_id, "data_type": data_type}
    )


def update_user_data(user_id, data_type, **attrs):
    """Update specific attributes on an item in the user-data table.

    Creates the item if it doesn't exist (upsert).
    """
    if not attrs:
        return

    expr_parts = []
    attr_names = {}
    attr_values = {}

    for i, (key, value) in enumerate(attrs.items()):
        placeholder_name = f"#k{i}"
        placeholder_value = f":v{i}"
        expr_parts.append(f"{placeholder_name} = {placeholder_value}")
        attr_names[placeholder_name] = key
        attr_values[placeholder_value] = value

    _user_data_table().update_item(
        Key={"phone_number": user_id, "data_type": data_type},
        UpdateExpression="SET " + ", ".join(expr_parts),
        ExpressionAttributeNames=attr_names,
        ExpressionAttributeValues=attr_values,
    )
