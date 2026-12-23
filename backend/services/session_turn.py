"""Running a server-driven turn until the forms it draws can be shown.

The agent draws a form by calling ``render_a2ui``, which ends its run. In the
general chat the browser then tells the agent about a form it could not draw, so
that it writes the form again. Here the server does: it judges each form itself
(:mod:`infrastructure.a2ui_validation`) and runs the agent again within the same
turn.
"""

import json
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing

from ag_ui.core import (
    BaseEvent,
    RunAgentInput,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    ToolCallResultEvent,
)
from ag_ui_adk import ADKAgent

from infrastructure.a2ui_validation import RENDER_FAILED_CODE, form_rejection
from infrastructure.client_tools import RENDER_A2UI_TOOL_NAME
from infrastructure.streamed_text_dedup import drop_restreamed_text
from services.session_inputs import answer_messages, open_client_calls

#: How often in one turn the agent may be told to write its forms again. A form
#: still broken after that is left open, with an error banner in its place.
MAX_FORM_REWRITES = 3


#: Judges a drawable form further: takes its call's arguments, and returns what is
#: wrong with it, if anything.
FormCheck = Callable[[str], Awaitable[str | None]]


async def run_turn_events(
    agent: ADKAgent, input_data: RunAgentInput, check_form: FormCheck | None = None
) -> AsyncGenerator[BaseEvent, None]:
    """Run a turn's agent, having it rewrite any form that cannot be drawn.

    However often the agent runs, the events read as one run: a single
    ``RUN_STARTED`` and ``RUN_FINISHED``, with a ``TOOL_CALL_RESULT`` for each
    broken form, which so no longer counts as open. Only broken forms are
    answered. When the same run also drew a sound one, ag-ui-adk keeps the
    report and resumes the agent once the user has answered that form.

    Args:
        agent: The agent to run.
        input_data: The turn's input.
        check_form: A further check a form has to pass, besides being drawable.

    Yields:
        The turn's AG-UI events, in order.
    """
    for rewrites in range(MAX_FORM_REWRITES + 1):
        events: list[BaseEvent] = []
        finished: RunFinishedEvent | None = None
        async with aclosing(drop_restreamed_text(agent.run(input_data))) as stream:
            async for event in stream:
                if isinstance(event, RunFinishedEvent):
                    finished = event
                    continue
                events.append(event)
                if not (rewrites and isinstance(event, RunStartedEvent)):
                    yield event
        if finished is None:
            return
        failures = (
            []
            if rewrites == MAX_FORM_REWRITES
            or any(isinstance(e, RunErrorEvent) for e in events)
            else await _failed_forms(events, check_form)
        )
        if not failures:
            yield finished
            return
        for call_id, content in failures:
            yield ToolCallResultEvent(
                message_id=str(uuid.uuid4()), tool_call_id=call_id, content=content
            )
        input_data = input_data.model_copy(
            update={
                "messages": answer_messages(
                    [
                        (call_id, RENDER_A2UI_TOOL_NAME, content)
                        for call_id, content in failures
                    ]
                )
            }
        )


async def _failed_forms(
    events: Sequence[BaseEvent], check_form: FormCheck | None
) -> list[tuple[str, str]]:
    """Return each open form that has to be rewritten: its call id and tool result."""
    failures = []
    for call_id, (name, arguments) in open_client_calls(events).items():
        if name != RENDER_A2UI_TOOL_NAME:
            continue
        error = form_rejection(arguments)
        if error is None and check_form is not None:
            error = await check_form(arguments)
        if error is not None:
            result = {"status": "failed", "code": RENDER_FAILED_CODE, "error": error}
            failures.append((call_id, json.dumps(result)))
    return failures
