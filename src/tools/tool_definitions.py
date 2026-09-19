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
                        "Create a proactive reminder. Use interval_hours for a RECURRING reminder "
                        "(e.g. 24 = daily), OR remind_at for a ONE-OFF reminder at a specific time. "
                        "Provide exactly one of the two."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "description": {
                                    "type": "string",
                                    "description": "What to remind the user about.",
                                },
                                "interval_hours": {
                                    "type": "number",
                                    "description": "For recurring reminders: hours between sends (e.g. 24 daily, 168 weekly).",
                                },
                                "remind_at": {
                                    "type": "string",
                                    "description": "For one-off reminders: ISO datetime (YYYY-MM-DDTHH:MM, US Eastern). Convert relative times using the current date/time in the system prompt.",
                                },
                            },
                            "required": ["description"],
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "delete_reminder",
                    "description": (
                        "Delete (deactivate) a reminder by its description. "
                        "Finds the matching active reminder and marks it inactive."
                    ),
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "description": {
                                    "type": "string",
                                    "description": "Description of the reminder to delete (must match an active reminder).",
                                },
                            },
                            "required": ["description"],
                        }
                    },
                }
            },
        ]
    }
