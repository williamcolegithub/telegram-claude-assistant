"""Execute tool calls from Bedrock Converse API responses."""

import uuid
import logging
from datetime import timedelta
from decimal import Decimal

from services.dynamo_client import (
    put_user_data,
    get_user_data,
    delete_user_data,
    update_user_data,
    get_all_user_data,
    query_user_data_by_prefix,
)
from utils.clock import (
    DAYS_OF_WEEK,
    apply_quiet_hours,
    format_eastern,
    next_daily_fire,
    now_eastern,
    now_utc,
    parse_eastern,
    parse_time_of_day,
    reminder_fire_time,
    reminder_schedule_kind,
    today_eastern_str,
)

logger = logging.getLogger(__name__)

PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}


def execute_tool(tool_name, tool_input, user_id):
    """Dispatch a tool call to the appropriate handler.

    Args:
        tool_name: Name of the tool to execute.
        tool_input: Dict of tool input parameters.
        user_id: User identifier (phone number or tg:<chat_id>).

    Returns:
        Dict with tool result (JSON-serializable).
    """
    try:
        handlers = {
            "save_list": _save_list,
            "get_list": _get_list,
            "list_lists": _list_lists,
            "add_to_list": _add_to_list,
            "remove_from_list": _remove_from_list,
            "rename_list": _rename_list,
            "delete_list": _delete_list,
            "update_profile": _update_profile,
            "save_note": _save_note,
            "get_notes": _get_notes,
            "delete_note": _delete_note,
            "add_task": _add_task,
            "list_tasks": _list_tasks,
            "complete_task": _complete_task,
            "get_today": _get_today,
            "get_overview": _get_overview,
            "create_reminder": _create_reminder,
            "list_reminders": _list_reminders,
            "delete_reminder": _delete_reminder,
        }

        handler = handlers.get(tool_name)
        if not handler:
            return {"error": f"Unknown tool: {tool_name}"}

        return _to_serializable(handler(tool_input, user_id))

    except Exception as e:
        logger.exception("Tool execution failed: %s", tool_name)
        return {"error": str(e)}


def _to_serializable(value):
    """Convert DynamoDB Decimals to native ints/floats so tool results serialize for Bedrock."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: _to_serializable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_serializable(v) for v in value]
    return value


def _save_list(tool_input, user_id):
    name = tool_input["name"].lower().strip()
    items = tool_input["items"]
    data_type = f"list#{name}"
    put_user_data(user_id, data_type, items=items)
    return {"status": "saved", "name": name, "item_count": len(items)}


def _get_list(tool_input, user_id):
    name = tool_input["name"].lower().strip()
    data_type = f"list#{name}"
    item = get_user_data(user_id, data_type)
    if not item:
        return {"error": f"No list found with name '{name}'"}
    return {"name": name, "items": item.get("items", [])}


def _list_lists(tool_input, user_id):
    items = query_user_data_by_prefix(user_id, "list#")
    lists = [
        {"name": item["data_type"][5:], "item_count": len(item.get("items", []))}
        for item in items
    ]
    return {"lists": lists, "count": len(lists)}


def _add_to_list(tool_input, user_id):
    """Append items to a list without overwriting existing ones. Creates the list if missing."""
    name = tool_input["name"].lower().strip()
    new_items = tool_input["items"]
    data_type = f"list#{name}"

    existing = get_user_data(user_id, data_type)
    items = list(existing.get("items", [])) if existing else []

    seen = {i.lower().strip() for i in items}
    for entry in new_items:
        if entry.lower().strip() not in seen:
            items.append(entry)
            seen.add(entry.lower().strip())

    put_user_data(user_id, data_type, items=items)
    return {"status": "updated", "name": name, "items": items, "item_count": len(items)}


def _remove_from_list(tool_input, user_id):
    """Remove specific items from a list (case-insensitive match)."""
    name = tool_input["name"].lower().strip()
    to_remove = {i.lower().strip() for i in tool_input["items"]}
    data_type = f"list#{name}"

    existing = get_user_data(user_id, data_type)
    if not existing:
        return {"error": f"No list found with name '{name}'"}

    items = [i for i in existing.get("items", []) if i.lower().strip() not in to_remove]
    put_user_data(user_id, data_type, items=items)
    return {"status": "updated", "name": name, "items": items, "item_count": len(items)}


def _rename_list(tool_input, user_id):
    old = tool_input["old_name"].lower().strip()
    new = tool_input["new_name"].lower().strip()
    existing = get_user_data(user_id, f"list#{old}")
    if not existing:
        return {"error": f"No list found with name '{old}'"}
    put_user_data(user_id, f"list#{new}", items=existing.get("items", []))
    delete_user_data(user_id, f"list#{old}")
    return {"status": "renamed", "old_name": old, "new_name": new}


def _delete_list(tool_input, user_id):
    name = tool_input["name"].lower().strip()
    data_type = f"list#{name}"
    delete_user_data(user_id, data_type)
    return {"status": "deleted", "name": name}


def _update_profile(tool_input, user_id):
    fields = {k: v for k, v in tool_input.items() if v is not None}
    if not fields:
        return {"error": "No fields provided to update"}
    update_user_data(user_id, "profile", **fields)
    return {"status": "updated", "fields": list(fields.keys())}


# ---------------------------------------------------------------------------
# Notes — freeform knowledge keyed by topic/goal
# ---------------------------------------------------------------------------


def _save_note(tool_input, user_id):
    """Save a freeform knowledge note tagged with a topic (e.g. a goal name)."""
    text = tool_input["text"]
    topic = (tool_input.get("topic") or "general").lower().strip() or "general"
    note_id = uuid.uuid4().hex[:8]
    created = now_eastern().isoformat()

    put_user_data(
        user_id,
        f"note#{note_id}",
        topic=topic,
        text=text,
        created=created,
    )
    return {"status": "saved", "note_id": note_id, "topic": topic}


def _get_notes(tool_input, user_id):
    """Retrieve notes, optionally filtered by topic and/or a keyword query."""
    topic = tool_input.get("topic")
    query = tool_input.get("query")
    topic_norm = topic.lower().strip() if topic else None
    query_norm = query.lower().strip() if query else None

    notes = []
    for item in query_user_data_by_prefix(user_id, "note#"):
        item_topic = item.get("topic", "")
        item_text = item.get("text", "")
        if topic_norm and item_topic.lower() != topic_norm:
            continue
        if query_norm and query_norm not in item_text.lower() and query_norm not in item_topic.lower():
            continue
        notes.append({
            "note_id": item["data_type"][5:],
            "topic": item_topic,
            "text": item_text,
            "created": item.get("created", ""),
        })

    notes.sort(key=lambda n: n["created"])
    return {"notes": notes, "count": len(notes)}


def _delete_note(tool_input, user_id):
    note_id = tool_input["note_id"].strip()
    delete_user_data(user_id, f"note#{note_id}")
    return {"status": "deleted", "note_id": note_id}


# ---------------------------------------------------------------------------
# Tasks — time- and status-aware to-dos (due dates, priority, done tracking)
# ---------------------------------------------------------------------------


def _task_view(item):
    return {
        "task_id": item["data_type"][5:],
        "description": item.get("description", ""),
        "due": item.get("due", ""),
        "priority": item.get("priority", "normal"),
        "topic": item.get("topic", ""),
        "status": item.get("status", "open"),
    }


def _task_sort_key(task):
    # Tasks with a due date come first (earliest first); ties broken by priority.
    return (task["due"] == "", task["due"], PRIORITY_RANK.get(task["priority"], 1))


def _add_task(tool_input, user_id):
    """Create a task with optional due date (YYYY-MM-DD), priority, and topic."""
    description = tool_input["description"]
    due = (tool_input.get("due") or "").strip()
    priority = (tool_input.get("priority") or "normal").lower().strip()
    if priority not in PRIORITY_RANK:
        priority = "normal"
    topic = (tool_input.get("topic") or "").lower().strip()
    task_id = uuid.uuid4().hex[:8]

    put_user_data(
        user_id,
        f"task#{task_id}",
        description=description,
        due=due,
        priority=priority,
        topic=topic,
        status="open",
        created=now_eastern().isoformat(),
    )
    return {
        "status": "created",
        "task_id": task_id,
        "description": description,
        "due": due,
        "priority": priority,
        "topic": topic,
    }


def _list_tasks(tool_input, user_id):
    """List tasks. By default only open ones; pass include_done to see completed too."""
    include_done = bool(tool_input.get("include_done"))
    topic = tool_input.get("topic")
    topic_norm = topic.lower().strip() if topic else None

    tasks = []
    for item in query_user_data_by_prefix(user_id, "task#"):
        if not include_done and item.get("status") == "done":
            continue
        if topic_norm and item.get("topic", "").lower() != topic_norm:
            continue
        tasks.append(_task_view(item))

    tasks.sort(key=_task_sort_key)
    return {"tasks": tasks, "count": len(tasks)}


def _mark_task_done(item, user_id):
    """Flip one task item to done and return the success result."""
    data_type = item["data_type"]
    update_user_data(user_id, data_type, status="done", completed_at=now_eastern().isoformat())
    return {
        "status": "completed",
        "task_id": data_type[5:],
        "description": item.get("description", ""),
    }


def _complete_task(tool_input, user_id):
    """Mark a task done by task_id (preferred) or by description (exact, then partial)."""
    task_id = (tool_input.get("task_id") or "").strip()
    description = (tool_input.get("description") or "").strip()
    if not task_id and not description:
        return {"error": "Provide task_id or description of the task to complete."}

    items = list(query_user_data_by_prefix(user_id, "task#"))

    if task_id:
        for item in items:
            if item["data_type"][5:] == task_id:
                if item.get("status") == "done":
                    return {"error": f"Task '{item.get('description', '')}' is already done."}
                return _mark_task_done(item, user_id)
        return {"error": f"No task with id '{task_id}'."}

    open_items = [i for i in items if i.get("status") != "done"]
    desc = description.lower()

    for item in open_items:
        if item.get("description", "").lower().strip() == desc:
            return _mark_task_done(item, user_id)

    # Fall back to partial matching so paraphrased descriptions still work.
    partial = [i for i in open_items if desc in i.get("description", "").lower()]
    if len(partial) == 1:
        return _mark_task_done(partial[0], user_id)
    if len(partial) > 1:
        candidates = [
            {"task_id": i["data_type"][5:], "description": i.get("description", "")}
            for i in partial
        ]
        return {
            "error": f"Several open tasks match '{description}'. Ask the user which one, "
            "then call complete_task again with the task_id.",
            "candidates": candidates,
        }

    done_match = [
        i
        for i in items
        if i.get("status") == "done" and desc in i.get("description", "").lower()
    ]
    if done_match:
        return {"error": f"Task '{done_match[0].get('description', '')}' is already done."}

    return {"error": f"No open task matching '{description}'"}


def _get_today(tool_input, user_id):
    """Return what's on the plate today: overdue, due today, and high-priority open tasks."""
    today = today_eastern_str()
    overdue, due_today, high_priority = [], [], []

    for item in query_user_data_by_prefix(user_id, "task#"):
        if item.get("status") == "done":
            continue
        view = _task_view(item)
        due = view["due"]
        if due and due < today:
            overdue.append(view)
        elif due and due == today:
            due_today.append(view)
        elif not due and view["priority"] == "high":
            high_priority.append(view)

    overdue.sort(key=_task_sort_key)
    due_today.sort(key=_task_sort_key)
    return {
        "date": today,
        "overdue": overdue,
        "due_today": due_today,
        "high_priority": high_priority,
    }


def _get_overview(tool_input, user_id):
    """Return the full knowledge base for a user: profile, lists, notes, active reminders.

    This is the grounding call for broad questions like "what's on my agenda" —
    answers should come from here, never from conversation memory.
    """
    profile, lists, notes, tasks, reminders = {}, [], [], [], []

    for item in get_all_user_data(user_id):
        dt = item.get("data_type", "")
        if dt == "profile":
            profile = {k: item[k] for k in ("name", "preferences", "goals") if k in item}
        elif dt.startswith("list#"):
            lists.append({"name": dt[5:], "items": item.get("items", [])})
        elif dt.startswith("note#"):
            notes.append({
                "note_id": dt[5:],
                "topic": item.get("topic", ""),
                "text": item.get("text", ""),
                "created": item.get("created", ""),
            })
        elif dt.startswith("task#") and item.get("status") != "done":
            tasks.append(_task_view(item))
        elif dt.startswith("reminder") and item.get("active") == "true":
            reminders.append(_reminder_view(item))

    notes.sort(key=lambda n: n["created"])
    tasks.sort(key=_task_sort_key)
    return {
        "profile": profile,
        "lists": lists,
        "notes": notes,
        "tasks": tasks,
        "reminders": reminders,
    }


# ---------------------------------------------------------------------------
# Reminders — one-off, daily at a local time, or every N hours
# ---------------------------------------------------------------------------

# Anything shorter would fire faster than the sender's one-minute cadence allows.
MIN_INTERVAL_HOURS = 0.25


def _reminder_id(data_type):
    """The id portion of a reminder sort key ("reminder#abc" -> "abc")."""
    return data_type.split("#", 1)[1] if "#" in data_type else data_type


def _schedule_summary(item):
    """A short, human-readable description of when a reminder repeats."""
    kind = reminder_schedule_kind(item)
    if kind == "once":
        return "one-off"
    if kind == "daily":
        days = item.get("days_of_week") or []
        when = f"daily at {item.get('time_of_day', '')}"
        return when + (" on " + ", ".join(days) if days else "")
    hours = item.get("interval_hours", "")
    return f"every {_to_serializable(hours)} hours"


def _reminder_view(item):
    """The shared shape returned by list_reminders and get_overview."""
    fire_at = reminder_fire_time(item, now_utc())
    return {
        "reminder_id": _reminder_id(item.get("data_type", "")),
        "description": item.get("description", ""),
        "schedule": _schedule_summary(item),
        "next_fire_local": format_eastern(fire_at) if fire_at else "",
    }


def _active_reminders(user_id):
    """Every active reminder row for a user, legacy sort keys included."""
    return [
        item
        for item in query_user_data_by_prefix(user_id, "reminder")
        if item.get("active") == "true"
    ]


def _create_reminder(tool_input, user_id):
    """Create a reminder: one-off (remind_at), daily (daily_at), or every N hours."""
    description = tool_input["description"]
    remind_at = (tool_input.get("remind_at") or "").strip()
    daily_at = (tool_input.get("daily_at") or "").strip()
    interval_hours = tool_input.get("interval_hours")

    provided = [bool(remind_at), bool(daily_at), interval_hours is not None]
    if sum(provided) != 1:
        return {
            "error": "Provide exactly one of remind_at (one-off), daily_at "
                     "(every day at a local time), or interval_hours (every N hours)."
        }

    now = now_utc()
    attrs = {
        "active": "true",
        "description": description,
        "briefing": "true" if tool_input.get("briefing") else "false",
        "attempts": 0,
    }

    if remind_at:
        try:
            fire_at = parse_eastern(remind_at)
        except ValueError:
            return {"error": f"remind_at must look like YYYY-MM-DDTHH:MM, got '{remind_at}'."}
        if fire_at <= now:
            return {
                "error": f"remind_at '{remind_at}' is in the past. "
                         f"The current US Eastern time is {format_eastern(now)}."
            }
        attrs["schedule_kind"] = "once"
        attrs["remind_at"] = remind_at
        attrs["one_off"] = "true"

    elif daily_at:
        if not parse_time_of_day(daily_at):
            return {"error": f"daily_at must be a 24-hour HH:MM time, got '{daily_at}'."}
        days = [d.lower().strip() for d in (tool_input.get("days_of_week") or [])]
        unknown = [d for d in days if d not in DAYS_OF_WEEK]
        if unknown:
            return {
                "error": f"Unknown day names {unknown}. Use {', '.join(DAYS_OF_WEEK)}."
            }
        fire_at = next_daily_fire(daily_at, days, now)
        attrs["schedule_kind"] = "daily"
        attrs["time_of_day"] = daily_at
        if days:
            attrs["days_of_week"] = days

    else:
        try:
            hours = float(interval_hours)
        except (TypeError, ValueError):
            return {"error": f"interval_hours must be a number, got '{interval_hours}'."}
        if hours < MIN_INTERVAL_HOURS:
            return {"error": f"interval_hours must be at least {MIN_INTERVAL_HOURS}."}
        # Decimal, not float — DynamoDB rejects floats.
        attrs["schedule_kind"] = "interval"
        attrs["interval_hours"] = Decimal(str(hours))
        fire_at = apply_quiet_hours(now + timedelta(hours=hours))

    # Look up user name for reminder personalization
    profile = get_user_data(user_id, "profile")
    attrs["user_name"] = profile.get("name", "") if profile else ""
    attrs["next_fire_at"] = fire_at.isoformat()

    reminder_id = uuid.uuid4().hex[:8]
    put_user_data(user_id, f"reminder#{reminder_id}", **attrs)
    return {
        "status": "created",
        "reminder_id": reminder_id,
        "description": description,
        "schedule_kind": attrs["schedule_kind"],
        "next_fire_at": attrs["next_fire_at"],
        "next_fire_local": format_eastern(fire_at),
    }


def _list_reminders(tool_input, user_id):
    """List the user's active reminders with their ids and next fire times."""
    reminders = [_reminder_view(item) for item in _active_reminders(user_id)]
    return {"reminders": reminders, "count": len(reminders)}


def _delete_reminder(tool_input, user_id):
    """Deactivate a reminder by reminder_id, or by an exact or unique partial description."""
    reminder_id = (tool_input.get("reminder_id") or "").strip()
    description = (tool_input.get("description") or "").strip()
    if not reminder_id and not description:
        return {"error": "Provide reminder_id (preferred) or description."}

    active = _active_reminders(user_id)

    if reminder_id:
        for item in active:
            if _reminder_id(item["data_type"]) == reminder_id:
                update_user_data(user_id, item["data_type"], active="false")
                return {
                    "status": "deleted",
                    "reminder_id": reminder_id,
                    "description": item.get("description", ""),
                }
        return {"error": f"No active reminder with id '{reminder_id}'"}

    needle = description.lower()
    matches = [i for i in active if i.get("description", "").lower().strip() == needle]
    if not matches:
        matches = [i for i in active if needle in i.get("description", "").lower()]

    if not matches:
        return {"error": f"No active reminder found matching '{description}'"}
    if len(matches) > 1:
        return {
            "error": f"Several reminders match '{description}'. Ask which one, "
                     "then call delete_reminder with its reminder_id.",
            "candidates": [_reminder_view(i) for i in matches],
        }

    item = matches[0]
    update_user_data(user_id, item["data_type"], active="false")
    return {
        "status": "deleted",
        "reminder_id": _reminder_id(item["data_type"]),
        "data_type": item["data_type"],
        "description": item.get("description", ""),
    }
