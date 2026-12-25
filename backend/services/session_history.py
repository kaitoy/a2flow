"""Reading a server-run session's chat history, and where to stream it from.

Shared by a workflow execution's sessions and a workflow's design session: both
run their turns on the server (:mod:`services.session_runner`) and stream them
through :mod:`services.session_stream`, so a viewer's history has to stop where
the turn under way began -- the stream replays the rest -- and show the message
that turn is answering, which reaches the ADK session only once the turn ends.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from google.adk.sessions import Session

from infrastructure.turn_context import visible_messages
from models.execution_session import ExecutionSession, SessionHistory
from models.message_meta import MessageScope
from repositories.message_meta import MessageMetaRepository
from repositories.session_stream import SessionStreamRepository
from services import session_attribution


async def read_session_history(
    *,
    session_id: str,
    row: ExecutionSession | None,
    stream: SessionStreamRepository,
    meta: MessageMetaRepository,
    scope: MessageScope,
    load_session: Callable[[], Awaitable[Session | None]],
) -> SessionHistory:
    """Return a session's chat history and the cursor to stream it from.

    While a turn is under way, the history stops where that turn began and the
    cursor points at the turn's first streamed event: a viewer joining mid-turn
    gets the turn from the stream, once, instead of half of it twice. The cursor
    is read before the history, so an event written in between is streamed
    rather than lost. A turn's own message is only in the history once the turn
    ends, so while one is queued or running its message is appended (under a
    fresh id) and ``running`` is set.

    Args:
        session_id: The ADK session to read.
        row: The session's row, or ``None`` when it has none yet (a design
            session that has never been given input).
        stream: Repository holding the session's streamed events.
        meta: Repository holding the chat's sender and task attribution.
        scope: The chat the attribution belongs to.
        load_session: Loads the ADK session; called after the cursor is read.

    Returns:
        The messages, with attribution merged in, and the stream cursor.
    """
    active_run_id = row.active_run_id if row is not None else None
    cursor = await stream.cursor_before_run(session_id, active_run_id)
    session = await load_session()
    messages: list[dict[str, Any]] = []
    if session is not None:
        end = row.run_event_index if row is not None and active_run_id else None
        # A branch's leading events are its parent's history, copied when it
        # forked; its own chat starts after them.
        start = row.fork_event_count if row is not None else 0
        messages = session_attribution.merge_message_meta(
            visible_messages(session.events[start:end]),
            await meta.meta_for_session(scope),
        )
    # The queued or running turn's message reaches the history only once the
    # turn ends, and the stream never carries it: show it now.
    pending = row.pending_input if row is not None else None
    if pending is not None and pending.get("text"):
        messages.append(
            {
                "id": str(uuid.uuid4()),
                "role": "user",
                "content": pending["text"],
                "senderUserId": pending.get("sender_id"),
                "workflowTaskId": None,
            }
        )
    return SessionHistory(
        messages=messages, stream_cursor=cursor, running=pending is not None
    )
