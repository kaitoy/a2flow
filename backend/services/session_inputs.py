"""What a server-driven turn is given, and what it leaves waiting.

A turn the browser drives arrives as a ready-made list of AG-UI messages. A turn
the server drives (:mod:`services.session_runner`) starts from a
:class:`SessionInput` -- the one piece of input queued on the session -- and
this module turns it into the same messages the browser would have sent:

* a ``tool_result`` answers one paused client-tool call (an approval's
  decision), and is preceded by a carrier assistant message naming the call,
  which ag-ui-adk needs to name the FunctionResponse;
* every *other* paused ``render_a2ui`` call is acknowledged with the no-op
  ``{"status": "rendered"}`` result, as ``buildRenderAckMessages`` does in
  ``frontend/src/lib/a2uiAction.ts`` -- a turn resumed with a call of its own
  still unanswered is rejected by the provider.

After the turn, :func:`waiting_on_from_events` reads its event stream for the
client-tool calls it left unanswered: what the next turn has to resume.
"""

import json
import uuid
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from ag_ui.core import (
    AssistantMessage,
    BaseEvent,
    FunctionCall,
    Message,
    ToolCall,
    ToolCallArgsEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
    ToolMessage,
    UserMessage,
)
from pydantic import BaseModel

from infrastructure.client_tools import (
    CLIENT_TOOL_NAMES,
    RENDER_A2UI_TOOL_NAME,
    RENDER_APPROVAL_TOOL_NAME,
)
from infrastructure.data_collection import collection_task_id
from models.execution_session import SessionInputCreate
from repositories.exceptions import SessionInputValidationError
from services.session_attribution import RENDER_ACK_RESPONSE

#: The first message of every run, sent on its initiator's behalf when the run
#: is created. The design was approved by publishing it, so it asks for no
#: confirmation.
EXECUTION_KICKOFF_PROMPT = "Start the workflow: execute the registered tasks."

#: What the agent is told when a turn resumes a session whose last turn was
#: cut off -- its process died mid-turn -- so it re-reads its tasks rather
#: than assuming the work it was doing finished.
RECOVERY_PROMPT = (
    "The previous turn was interrupted before it finished. Call "
    "list_workflow_tasks to see where the run stands, then continue."
)

#: The recovery prompt of a design session, whose agent works on task templates
#: rather than tasks.
DESIGN_RECOVERY_PROMPT = (
    "The previous turn was interrupted before it finished. Call "
    "list_task_templates to see where the design stands, then continue."
)


class SessionInput(BaseModel):
    """The one piece of input queued on a session for its next server-driven turn.

    Attributes:
        kind: ``message`` sends ``text`` as a user message; ``tool_result``
            answers the paused call ``tool_call_id`` with ``content``;
            ``recovery`` resumes a turn that was cut off (see
            :data:`RECOVERY_PROMPT`); ``assigned`` tells the session, in
            ``text``, about tasks the server just assigned it -- sent like a
            message, but never followed by another such note
            (:func:`services.session_settle.settle_turn`); ``scheduled``
            wakes a session whose ``wait_until`` time has come, telling it so
            in ``text``; ``generation`` sends ``text``, the request a workflow
            was generated from, as the first message of its design session,
            and finishes the generation once the turn ends
            (:func:`services.workflow_design.finish_workflow_generation`).
        text: The user message, for ``message`` and ``generation``; for
            ``recovery``, a prompt to send instead of :data:`RECOVERY_PROMPT`.
        tool_call_id: The paused call being answered, for ``tool_result``.
        content: The answer, for ``tool_result``.
        sender_id: Who the turn's new messages are attributed to in the shared
            chat, or ``None`` for input nobody typed (the recovery prompt).
        acting_user_id: Whose authority the turn's tools act with -- the
            person who typed the input. ``None`` runs the turn as the run's
            initiator: input the server produced (kickoff, recovery), and an
            approval decision or the answer to an input request, which resume
            the run on the initiator's behalf.
    """

    kind: Literal[
        "message", "tool_result", "recovery", "assigned", "scheduled", "generation"
    ]
    text: str | None = None
    tool_call_id: str | None = None
    content: str | None = None
    sender_id: str | None = None
    acting_user_id: str | None = None


class WaitingCall(BaseModel):
    """A client-tool call a turn left unanswered.

    Attributes:
        tool_call_id: The id the call was streamed under -- the one a result
            must name to resume it.
        name: ``render_approval`` or ``render_a2ui``.
        approval_id: For ``render_approval``, the approval it shows.
        task_id: For a ``render_a2ui`` form collecting a task's data
            (:mod:`infrastructure.data_collection`), that task.
    """

    tool_call_id: str
    name: str
    approval_id: str | None = None
    task_id: str | None = None


def waits_on_form(waiting_on: Iterable[WaitingCall], tool_call_id: str) -> bool:
    """Whether a session waits on the form the call ``tool_call_id`` drew.

    Args:
        waiting_on: The calls the session's last turn left unanswered.
        tool_call_id: The ``render_a2ui`` call.

    Returns:
        ``True`` while that form is open.
    """
    return any(
        c.tool_call_id == tool_call_id and c.name == RENDER_A2UI_TOOL_NAME
        for c in waiting_on
    )


def input_from_request(
    data: SessionInputCreate, waiting_on: Sequence[WaitingCall], sender_id: str
) -> SessionInput:
    """Turn what a person sent to a session into the input its next turn runs on.

    The turn acts with the sender's own authority, and its messages are
    attributed to them. Checks only what every session kind requires; who may
    send it, and when, is the caller's to check.

    Args:
        data: A chat message, or the answer to a form the session waits on.
        waiting_on: The calls the session's last turn left unanswered.
        sender_id: The person sending it.

    Returns:
        A ``tool_result`` for a form's answer, a ``message`` otherwise.

    Raises:
        SessionInputValidationError: If the message is empty, or the answer is
            for a form the session is not waiting on or declines one.
    """
    if data.a2ui_action is not None:
        if not waits_on_form(waiting_on, data.a2ui_action.tool_call_id):
            raise SessionInputValidationError("the session is not waiting on that form")
        if data.a2ui_action.declined:
            raise SessionInputValidationError(
                "only a form addressed to someone can be declined"
            )
        return SessionInput(
            kind="tool_result",
            tool_call_id=data.a2ui_action.tool_call_id,
            content=data.a2ui_action.content,
            sender_id=sender_id,
            acting_user_id=sender_id,
        )
    text = (data.message or "").strip()
    if not text:
        raise SessionInputValidationError("the message is empty")
    return SessionInput(
        kind="message", text=text, sender_id=sender_id, acting_user_id=sender_id
    )


def remaining_calls(
    previous: Sequence[WaitingCall],
    session_input: SessionInput,
    events: Iterable[BaseEvent],
) -> list[WaitingCall]:
    """Return what a session waits on once a turn on ``session_input`` has run.

    What it waited on before, minus what the turn answered
    (:func:`answered_calls`), plus the client-tool calls the turn left open.

    Args:
        previous: The calls the session waited on before the turn.
        session_input: The input the turn ran on.
        events: The AG-UI events the turn produced.

    Returns:
        The calls still open.
    """
    answered = set(answered_calls(previous, session_input))
    return [
        c for c in previous if c.tool_call_id not in answered
    ] + waiting_on_from_events(events)


def answered_calls(
    waiting_on: Sequence[WaitingCall], session_input: SessionInput
) -> list[str]:
    """Return the ids of the waited-on calls a turn on ``session_input`` closes.

    That is every ``render_a2ui`` call -- :func:`build_messages` acknowledges
    each one, so a form left unanswered by a typed reply is no longer waited
    on -- plus the call a ``tool_result`` answers.

    Args:
        waiting_on: The calls the session's last turn left unanswered.
        session_input: The input the turn runs on.

    Returns:
        The closed calls' ids.
    """
    ids = [c.tool_call_id for c in waiting_on if c.name == RENDER_A2UI_TOOL_NAME]
    if session_input.kind == "tool_result" and session_input.tool_call_id:
        ids.append(session_input.tool_call_id)
    return ids


def answer_messages(results: Sequence[tuple[str, str, str]]) -> list[Message]:
    """Return the messages that answer client-tool calls.

    Args:
        results: Each answered call's id, its tool's name, and the answer.

    Returns:
        A carrier naming every call, then one ``tool`` message per answer; empty
        when there is nothing to answer.
    """
    if not results:
        return []
    carrier = AssistantMessage(
        id=str(uuid.uuid4()),
        role="assistant",
        tool_calls=[
            ToolCall(
                id=call_id,
                type="function",
                function=FunctionCall(name=name, arguments="{}"),
            )
            for call_id, name, _ in results
        ],
    )
    return [
        carrier,
        *(
            ToolMessage(
                id=str(uuid.uuid4()),
                role="tool",
                tool_call_id=call_id,
                content=content,
            )
            for call_id, _, content in results
        ),
    ]


def build_messages(
    waiting_on: Sequence[WaitingCall], session_input: SessionInput
) -> list[Message]:
    """Return the AG-UI messages a server-driven turn sends for ``session_input``.

    Args:
        waiting_on: The calls the session's last turn left unanswered.
        session_input: The input to run the turn on.

    Returns:
        A carrier naming every call being answered, one ``tool`` message per
        answer, then the user message if there is one.
    """
    answered = (
        session_input.tool_call_id if session_input.kind == "tool_result" else None
    )
    results: list[tuple[str, str, str]] = [
        (call.tool_call_id, call.name, json.dumps(RENDER_ACK_RESPONSE))
        for call in waiting_on
        if call.name == RENDER_A2UI_TOOL_NAME and call.tool_call_id != answered
    ]
    if answered is not None:
        name = next(
            (c.name for c in waiting_on if c.tool_call_id == answered),
            RENDER_APPROVAL_TOOL_NAME,
        )
        results.append((answered, name, session_input.content or ""))

    messages = answer_messages(results)
    text = session_input.text
    if session_input.kind == "recovery":
        text = text or RECOVERY_PROMPT
    if text:
        messages.append(UserMessage(id=str(uuid.uuid4()), role="user", content=text))
    return messages


def open_client_calls(events: Iterable[BaseEvent]) -> dict[str, tuple[str, str]]:
    """Return the client-tool calls an event stream left unanswered.

    A client tool (``render_approval``, ``render_a2ui``) is executed by the
    browser, so a turn that calls one ends with the call open; a server tool's
    call is closed by its result within the same stream.

    Args:
        events: The AG-UI events the turn produced, in order.

    Returns:
        Each open call's tool name and streamed arguments, by the call's id, in
        the order the calls were made.
    """
    names: dict[str, str] = {}
    args: dict[str, str] = {}
    for event in events:
        if isinstance(event, ToolCallStartEvent):
            if event.tool_call_name in CLIENT_TOOL_NAMES:
                names[event.tool_call_id] = event.tool_call_name
                args[event.tool_call_id] = ""
        elif isinstance(event, ToolCallArgsEvent) and event.tool_call_id in args:
            args[event.tool_call_id] += event.delta
        elif isinstance(event, ToolCallResultEvent):
            names.pop(event.tool_call_id, None)
    return {call_id: (name, args[call_id]) for call_id, name in names.items()}


def waiting_on_from_events(events: Iterable[BaseEvent]) -> list[WaitingCall]:
    """Return what a turn left its session waiting on.

    Args:
        events: The AG-UI events the turn produced, in order.

    Returns:
        The turn's :func:`open_client_calls`, each with the approval id a
        ``render_approval`` call names, or the task a form collects data for.
    """
    return [
        WaitingCall(
            tool_call_id=call_id,
            name=name,
            approval_id=_approval_id(raw_args)
            if name == RENDER_APPROVAL_TOOL_NAME
            else None,
            task_id=collection_task_id(raw_args)
            if name == RENDER_A2UI_TOOL_NAME
            else None,
        )
        for call_id, (name, raw_args) in open_client_calls(events).items()
    ]


def _approval_id(raw_args: str) -> str | None:
    """Pull ``approvalId`` out of a ``render_approval`` call's streamed arguments."""
    try:
        parsed: Any = json.loads(raw_args)
    except ValueError:
        return None
    value = parsed.get("approvalId") if isinstance(parsed, dict) else None
    return value if isinstance(value, str) else None
