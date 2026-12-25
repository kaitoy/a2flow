"""Telling the agent what changes from turn to turn, without rewriting its past.

The current time, the session's files and the like change between the turns of
one conversation. In the system prompt they would change what comes before every
earlier reply, and Claude ties its thinking to exactly that: thinking whose
prefix changed is rejected or dropped, and the prompt cache is lost with it.

So they go into the turn's own user message, which is stored with the session
and sent unchanged from then on. Each is stated again only when it changes.
These parts are for the agent: whoever shows the conversation to a person reads
it through :func:`visible_messages`.
"""

from collections.abc import Iterable, Sequence

from ag_ui.core import Message
from ag_ui_adk import CONTEXT_STATE_KEY, adk_events_to_messages
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

#: Descriptions of the context entries that can change within a session.
CURRENT_TIME = "Current time"
SESSION_FILES = "Files attached to this session"
BRANCH_REPORTS = "Finished branch reports"
INPUT_REQUEST = "Input request"

#: The entries stated in the turn's message. Any other entry must keep its value
#: for the whole session: it is part of the system prompt.
TURN_CONTEXT = frozenset({CURRENT_TIME, SESSION_FILES, BRANCH_REPORTS, INPUT_REQUEST})

_TAG = "turn_context"
_OPEN = f"<{_TAG}"


def _defuse(text: str) -> str:
    """Return ``text`` unable to open or close a turn-context block."""
    return text.replace(_OPEN, f"&lt;{_TAG}").replace(f"</{_TAG}", f"&lt;/{_TAG}")


def _head(description: str) -> str:
    """Return the opening line of an entry's block."""
    return f'{_OPEN} name="{description}">\n'


def _is_turn_context(part: types.Part) -> bool:
    """Whether a stored message part is a turn-context block."""
    return bool(part.text and part.text.startswith(_OPEN))


def _last_stated(events: Sequence[Event], description: str) -> str | None:
    """Return the block that last stated an entry in a session, if any did."""
    head = _head(description)
    for event in reversed(events):
        if event.author != "user" or event.content is None:
            continue
        for part in event.content.parts or []:
            if part.text and part.text.startswith(head):
                return part.text
    return None


class TurnContextPlugin(BasePlugin):
    """Adds the turn's :data:`TURN_CONTEXT` entries to the message it sends.

    ADK stores the message this returns, so later requests repeat it as is. A
    person's own text cannot pass for such a block: its tags are escaped.
    """

    def __init__(self) -> None:
        """Name the plugin; it holds no state."""
        super().__init__(name="turn_context")

    async def on_user_message_callback(
        self, *, invocation_context: InvocationContext, user_message: types.Content
    ) -> types.Content | None:
        """Return the message with the entries that changed put before its text.

        A turn that only answers a tool call arrives with an empty text part
        (ag-ui-adk has stored the answer already), which the entries replace.
        """
        session = invocation_context.session
        stated: list[types.Part] = []
        for entry in session.state.get(CONTEXT_STATE_KEY) or []:
            description = entry["description"]
            if description not in TURN_CONTEXT:
                continue
            block = f"{_head(description)}{_defuse(entry['value'])}\n</{_TAG}>"
            if _last_stated(session.events, description) != block:
                stated.append(types.Part(text=block))
        parts = [
            part.model_copy(update={"text": _defuse(part.text)}) if part.text else part
            for part in user_message.parts or []
        ]
        if stated:
            parts = [p for p in parts if p.text is None or p.text.strip()]
        # A tool's answer has to come first in the message that carries it.
        answers = [p for p in parts if p.function_response]
        rest = [p for p in parts if not p.function_response]
        return types.Content(role=user_message.role, parts=answers + stated + rest)


def visible_messages(events: Iterable[Event]) -> list[Message]:
    """Convert a session's events to chat messages, leaving the turn context out.

    Args:
        events: The ADK session's events, in order.

    Returns:
        The messages people see; a message that held only turn context is gone.
    """
    shown: list[Event] = []
    for event in events:
        parts = (event.content.parts if event.content else None) or []
        if event.author == "user" and any(map(_is_turn_context, parts)):
            content = types.Content(
                role=event.content.role if event.content else None,
                parts=[p for p in parts if not _is_turn_context(p)],
            )
            event = event.model_copy(update={"content": content})
        shown.append(event)
    messages: list[Message] = adk_events_to_messages(shown)
    return messages
