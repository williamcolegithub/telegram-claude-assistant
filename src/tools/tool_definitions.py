"""Bedrock Converse API tool definitions for the assistant."""


def get_tool_config():
    """Return the Bedrock toolConfig dict with all tool specifications."""
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": "save_list",
                    "description": (
                        "Save or overwrite a named list for the user. "
                        "Use this for grocery lists, workout plans, meal plans, "
                        "to-do lists, or any collection of items the user wants to remember."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the list (e.g. 'groceries', 'leg day', 'meal plan').",
                                },
                                "items": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "The list items.",
                                },
                            },
                            "required": ["name", "items"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "get_list",
                    "description": (
                        "Retrieve a previously saved list by name. "
                        "Returns the list items or an error if not found."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the list to retrieve.",
                                },
                            },
                            "required": ["name"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "list_lists",
                    "description": (
                        "List the names of all of the user's saved lists, with item counts. "
                        "Use this when the user asks what lists they have, or before answering "
                        "broad questions so you know which lists exist."
                    ),
                    "inputSchema": {"json": {"type": "object", "properties": {}}},
                }
            },
            {
                "toolSpec": {
                    "name": "add_to_list",
                    "description": (
                        "Append items to an existing list WITHOUT overwriting the current contents. "
                        "Creates the list if it doesn't exist yet. Use this for 'add X to my list' "
                        "requests — prefer it over save_list, which replaces the whole list."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the list to add to.",
                                },
                                "items": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Items to append.",
                                },
                            },
                            "required": ["name", "items"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "remove_from_list",
                    "description": "Remove specific items from a saved list, leaving the rest intact.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the list to remove from.",
                                },
                                "items": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Items to remove.",
                                },
                            },
                            "required": ["name", "items"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "rename_list",
                    "description": "Rename a saved list, preserving its items.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "old_name": {"type": "string", "description": "Current list name."},
                                "new_name": {"type": "string", "description": "New list name."},
                            },
                            "required": ["old_name", "new_name"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "delete_list",
                    "description": "Delete a previously saved list by name.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the list to delete.",
                                },
                            },
                            "required": ["name"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "update_profile",
                    "description": (
                        "Update the user's profile with personal information. "
                        "Use this when the user shares their name, preferences, "
                        "goals, or other details they want remembered."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "User's name.",
                                },
                                "preferences": {
                                    "type": "string",
                                    "description": "User preferences (e.g. dietary restrictions, workout style).",
                                },
                                "goals": {
                                    "type": "string",
                                    "description": "User's goals (e.g. 'lose 10 lbs', 'run a 5K').",
                                },
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "save_note",
                    "description": (
                        "Save a freeform piece of knowledge the user shares — a fact, decision, "
                        "preference, plan detail, or anything they want remembered that isn't a "
                        "simple list. Tag it with a topic (usually a goal name) so it can be "
                        "retrieved later. Use this proactively whenever the user tells you "
                        "something worth keeping."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "text": {
                                    "type": "string",
                                    "description": "The knowledge to remember, in the user's terms.",
                                },
                                "topic": {
                                    "type": "string",
                                    "description": "Topic/goal this note belongs to (e.g. 'marathon', 'work', 'finances'). Defaults to 'general'.",
                                },
                            },
                            "required": ["text"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "get_notes",
                    "description": (
                        "Retrieve saved knowledge notes. Optionally filter by topic or a keyword "
                        "query. Use this to answer questions grounded in what the user has told you."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "topic": {
                                    "type": "string",
                                    "description": "Only return notes under this topic.",
                                },
                                "query": {
                                    "type": "string",
                                    "description": "Only return notes whose text or topic contains this keyword.",
                                },
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "delete_note",
                    "description": "Delete a saved note by its note_id (obtained from get_notes or get_overview).",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "note_id": {
                                    "type": "string",
                                    "description": "The id of the note to delete.",
                                },
                            },
                            "required": ["note_id"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "get_overview",
                    "description": (
                        "Get a complete snapshot of everything saved for the user: their profile, "
                        "ALL lists with items, ALL notes, and active reminders. ALWAYS call this "
                        "first for broad questions like 'what's on my agenda', 'what am I working "
                        "on', 'what do you know about me', or 'catch me up'. Answer from this data, "
                        "not from memory of the conversation."
                    ),
                    "inputSchema": {"json": {"type": "object", "properties": {}}},
                }
            },
            {
                "toolSpec": {
                    "name": "add_task",
                    "description": (
                        "Add a to-do task. Unlike a list item, a task can have a due date, a "
                        "priority, and gets marked done (not deleted) when finished. Use this when "
                        "the user has something to DO, especially with a deadline."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "description": {
                                    "type": "string",
                                    "description": "What needs to be done.",
                                },
                                "due": {
                                    "type": "string",
                                    "description": "Due date as YYYY-MM-DD. Convert relative dates ('Thursday', 'tomorrow') using the current date given in the system prompt. Omit if no deadline.",
                                },
                                "priority": {
                                    "type": "string",
                                    "enum": ["high", "normal", "low"],
                                    "description": "Task priority. Defaults to normal.",
                                },
                                "topic": {
                                    "type": "string",
                                    "description": "Goal/project this task belongs to (e.g. 'orimni freelance').",
                                },
                            },
                            "required": ["description"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "list_tasks",
                    "description": "List tasks, optionally filtered by topic. Open tasks only unless include_done is true.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "topic": {"type": "string", "description": "Only tasks under this topic."},
                                "include_done": {"type": "boolean", "description": "Include completed tasks."},
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "complete_task",
                    "description": (
                        "Mark a task as done. Keeps it as history rather than deleting it. Use "
                        "when the user says they finished or completed something. Pass task_id "
                        "when you have one from list_tasks, get_today, or get_overview; otherwise "
                        "pass description. At least one is required. If several open tasks match "
                        "the description, the result lists the candidates — ask the user which "
                        "one, then call again with its task_id."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "task_id": {
                                    "type": "string",
                                    "description": "Identifier of the task to complete. Preferred when known.",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Description of the completed task. Matched exactly, or as a unique partial match.",
                                },
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "get_today",
                    "description": (
                        "Get today's focus: overdue tasks, tasks due today, and high-priority open "
                        "tasks. Call this for 'what should I do today', 'what's due', or 'what's "
                        "urgent'. Answer from the returned data."
                    ),
                    "inputSchema": {"json": {"type": "object", "properties": {}}},
                }
            },
            {
                "toolSpec": {
                    "name": "create_reminder",
                    "description": (
                        "Create a proactive reminder. Provide EXACTLY ONE schedule field: "
                        "remind_at for a one-off at a specific date and time; daily_at for "
                        "every day at a local time (optionally narrowed with days_of_week); "
                        "interval_hours for every N hours. The result includes next_fire_local "
                        "— repeat that exact time back to the user when you confirm the "
                        "reminder, so they can correct it if it's wrong. Set nag when the "
                        "user wants to be chased until they confirm; the result then also "
                        "includes a nag summary to read back."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "description": {
                                    "type": "string",
                                    "description": "What to remind the user about.",
                                },
                                "remind_at": {
                                    "type": "string",
                                    "description": "One-off reminder: YYYY-MM-DDTHH:MM in US Eastern. Convert relative times ('tomorrow at 7', 'in 2 hours') using the current date/time in the system prompt. Must be in the future.",
                                },
                                "daily_at": {
                                    "type": "string",
                                    "description": "Recurring reminder: HH:MM 24-hour local time in US Eastern (e.g. '07:30'). Fires at that time every day.",
                                },
                                "days_of_week": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Only with daily_at: limit which days it fires, as 'mon','tue','wed','thu','fri','sat','sun'.",
                                },
                                "interval_hours": {
                                    "type": "number",
                                    "description": "Recurring reminder: hours between sends (minimum 0.25). The first send is one interval from now. Prefer daily_at when the user names a time of day.",
                                },
                                "briefing": {
                                    "type": "boolean",
                                    "description": "Set true only when the user asks for a briefing or check-in that should review their tasks, lists, and notes. Leave it off for ordinary nudges like 'lift weights'.",
                                },
                                "nag": {
                                    "type": "boolean",
                                    "description": "Set true when the user wants to be reminded again and again until they confirm — 'keep reminding me', 'until I dismiss it', 'nag me', 'don't let me ignore it'. Works with remind_at or daily_at only, never with interval_hours.",
                                },
                                "nag_interval_minutes": {
                                    "type": "integer",
                                    "description": "Only with nag: minutes between follow-ups, 1 to 120. Defaults to 5.",
                                },
                                "nag_max": {
                                    "type": "integer",
                                    "description": "Only with nag: how many follow-ups to send after the first one, 1 to 30. Defaults to 12. It stops there even if the user never answers.",
                                },
                            },
                            "required": ["description"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "list_reminders",
                    "description": (
                        "List the user's active reminders with their reminder_id, description, "
                        "schedule, and next fire time in US Eastern. Call this when the user asks "
                        "what reminders they have, and before deleting one you can't identify."
                    ),
                    "inputSchema": {"json": {"type": "object", "properties": {}}},
                }
            },
            {
                "toolSpec": {
                    "name": "delete_reminder",
                    "description": (
                        "Delete (deactivate) a reminder. Pass reminder_id when you have it "
                        "(from list_reminders or get_overview) — that is always unambiguous. "
                        "Otherwise pass description, which matches exactly or as a unique "
                        "partial match; if several reminders match you get the candidates back, "
                        "so ask the user which one and retry with its reminder_id."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "reminder_id": {
                                    "type": "string",
                                    "description": "The id of the reminder to delete. Preferred.",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "All or part of the reminder's description, if you don't have its id.",
                                },
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "dismiss_reminder",
                    "description": (
                        "Acknowledge a reminder that is waiting to be dismissed, so it "
                        "stops coming back. Call this when the user says they did it — "
                        "'done', 'did it', 'got it', 'ok', 'stop'. With no reminder_id it "
                        "dismisses everything awaiting dismissal, which is normally the "
                        "one that just fired. Dismissing something that wasn't waiting "
                        "changes nothing and is not an error."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "reminder_id": {
                                    "type": "string",
                                    "description": "The id of the reminder to dismiss. Leave it out to dismiss whatever is awaiting dismissal.",
                                },
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "snooze_reminder",
                    "description": (
                        "Push a reminder out by a few minutes when the user asks for more "
                        "time — 'not now', 'in 10 minutes', 'later'. With no reminder_id it "
                        "snoozes whatever is awaiting dismissal; if nothing is, you get an "
                        "error and should ask the user which reminder they mean. This also "
                        "re-arms a one-off reminder that already fired."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "reminder_id": {
                                    "type": "string",
                                    "description": "The id of the reminder to snooze. Leave it out to snooze whatever is awaiting dismissal.",
                                },
                                "minutes": {
                                    "type": "integer",
                                    "description": "How long to wait, 1 to 720 minutes. Defaults to 10.",
                                },
                            },
                        }
                    },
                }
            },
        ]
    }
