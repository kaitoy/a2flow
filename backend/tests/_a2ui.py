"""Builders of ``render_a2ui`` forms for tests of server-driven turns."""

import json
from typing import Any

from ag_ui.core import (
    EventType,
    RunFinishedEvent,
    RunStartedEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
)

#: The smallest form the renderer accepts.
VALID_COMPONENTS: list[dict[str, Any]] = [
    {"id": "root", "component": "Text", "text": "Hi"}
]

#: A form the renderer rejects: ``h2`` is no variant of ``Text`` in A2UI 1.0.
BROKEN_COMPONENTS: list[dict[str, Any]] = [{**VALID_COMPONENTS[0], "variant": "h2"}]


def form_call(
    call_id: str, form: dict[str, Any] | None = None, *, broken: bool = False
) -> list[Any]:
    """Return the events of one ``render_a2ui`` call, left open.

    ``form`` is the call's arguments, by default a minimal form.
    """
    components = BROKEN_COMPONENTS if broken else VALID_COMPONENTS
    return [
        ToolCallStartEvent(
            type=EventType.TOOL_CALL_START,
            tool_call_id=call_id,
            tool_call_name="render_a2ui",
        ),
        ToolCallArgsEvent(
            type=EventType.TOOL_CALL_ARGS,
            tool_call_id=call_id,
            delta=json.dumps(form or {"surfaceId": call_id, "components": components}),
        ),
        ToolCallEndEvent(type=EventType.TOOL_CALL_END, tool_call_id=call_id),
    ]


def form_turn(*calls: list[Any]) -> list[Any]:
    """Return the events of a turn that ends with the given calls open."""
    return [
        RunStartedEvent(type=EventType.RUN_STARTED, thread_id="t", run_id="r"),
        *(event for call in calls for event in call),
        RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="t", run_id="r"),
    ]
