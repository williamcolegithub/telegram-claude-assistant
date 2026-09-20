from tools.tool_definitions import get_tool_config


def test_get_tool_config_returns_valid_structure():
    config = get_tool_config()
    assert "tools" in config
    assert isinstance(config["tools"], list)
    assert len(config["tools"]) == 21


def test_each_tool_has_required_fields():
    config = get_tool_config()
    expected_names = {
        "save_list",
        "get_list",
        "list_lists",
        "add_to_list",
        "remove_from_list",
        "rename_list",
        "delete_list",
        "update_profile",
        "save_note",
        "get_notes",
        "delete_note",
        "add_task",
        "list_tasks",
        "complete_task",
        "get_today",
        "get_overview",
        "create_reminder",
        "list_reminders",
        "delete_reminder",
        "dismiss_reminder",
        "snooze_reminder",
    }
    actual_names = set()

    for tool in config["tools"]:
        spec = tool["toolSpec"]
        assert "name" in spec
        assert "description" in spec
        assert "inputSchema" in spec
        assert "json" in spec["inputSchema"]
        schema = spec["inputSchema"]["json"]
        assert schema["type"] == "object"
        assert "properties" in schema
        actual_names.add(spec["name"])

    assert actual_names == expected_names


def test_save_list_schema():
    config = get_tool_config()
    save_list = next(t for t in config["tools"] if t["toolSpec"]["name"] == "save_list")
    schema = save_list["toolSpec"]["inputSchema"]["json"]
    assert "name" in schema["properties"]
    assert "items" in schema["properties"]
    assert schema["required"] == ["name", "items"]


def test_update_profile_has_no_required_fields():
    """update_profile should accept any subset of profile fields."""
    config = get_tool_config()
    profile = next(t for t in config["tools"] if t["toolSpec"]["name"] == "update_profile")
    schema = profile["toolSpec"]["inputSchema"]["json"]
    assert "required" not in schema


def test_complete_task_accepts_task_id_or_description():
    """complete_task should take either identifier, with neither required on its own."""
    config = get_tool_config()
    complete = next(t for t in config["tools"] if t["toolSpec"]["name"] == "complete_task")
    schema = complete["toolSpec"]["inputSchema"]["json"]
    assert "task_id" in schema["properties"]
    assert "description" in schema["properties"]
    assert "required" not in schema


def _spec(name):
    for tool in get_tool_config()["tools"]:
        if tool["toolSpec"]["name"] == name:
            return tool["toolSpec"]
    raise AssertionError(f"no tool spec named {name}")


def test_create_reminder_offers_three_schedules():
    schema = _spec("create_reminder")["inputSchema"]["json"]
    props = schema["properties"]
    assert {"remind_at", "daily_at", "interval_hours"} <= set(props)
    assert props["days_of_week"]["type"] == "array"
    assert props["briefing"]["type"] == "boolean"
    assert schema["required"] == ["description"]
    # Claude must read the confirmed time back to the user.
    assert "next_fire_local" in _spec("create_reminder")["description"]


def test_delete_reminder_accepts_id_or_description():
    schema = _spec("delete_reminder")["inputSchema"]["json"]
    assert {"reminder_id", "description"} <= set(schema["properties"])
    # Neither is required on its own; the executor validates that one is present.
    assert "required" not in schema


def test_list_reminders_takes_no_input():
    schema = _spec("list_reminders")["inputSchema"]["json"]
    assert schema["properties"] == {}


def test_create_reminder_offers_nagging():
    props = _spec("create_reminder")["inputSchema"]["json"]["properties"]
    assert props["nag"]["type"] == "boolean"
    assert props["nag_interval_minutes"]["type"] == "integer"
    assert props["nag_max"]["type"] == "integer"
    # The phrases the user actually says must be in the description Claude reads.
    nag_description = props["nag"]["description"]
    for phrase in ("keep reminding me", "until I dismiss it", "nag me", "don't let me ignore it"):
        assert phrase in nag_description


def test_dismiss_reminder_takes_an_optional_id():
    schema = _spec("dismiss_reminder")["inputSchema"]["json"]
    assert set(schema["properties"]) == {"reminder_id"}
    assert "required" not in schema


def test_snooze_reminder_takes_an_optional_id_and_minutes():
    schema = _spec("snooze_reminder")["inputSchema"]["json"]
    assert set(schema["properties"]) == {"reminder_id", "minutes"}
    assert "required" not in schema
