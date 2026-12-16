"""ADK agent tool for asking someone other than the run's initiator for input.

The forms the execution agent renders are its initiator's to fill in. When a
task needs something another person knows, the agent calls :func:`request_input`
first, naming one destination, and then renders the form with ``render_a2ui``
as usual. The server pairs the two when the turn settles
(:func:`services.session_settle.settle_turn`), so the model never has to say
which form belongs to which request; the answer comes back as the form's
result, or as ``{"status": "declined", "reason": ...}`` when the person cannot
give it.

Everything about the destination -- who is eligible, the run's access-control
tags, the notifications -- is :mod:`infrastructure.approval_tools`' rule, minus
the ``approver`` role: ``list_users`` and ``list_user_groups`` offer the valid
ones with ``for_input=true``.

A draft run may mock the tool (:mod:`infrastructure.tool_mocks`): the
destination is still validated, but nobody is asked and the mock's response
stands in for the answer.
"""

from typing import Any

from google.adk.tools.tool_context import ToolContext
from pydantic import ValidationError

from infrastructure.approval_tools import (
    _destination_recipients,
    _drives_as_initiator,
    _mocked_request,
    _notify_recipients,
    _repos,
)
from infrastructure.workflow_task_tools import (
    _NO_SESSION,
    CONSULTATION_REFUSAL,
    _calling_session_id,
    _user_id,
    is_consultation_session,
)
from models.input_request import (
    InputRequest,
    InputRequestCreate,
    InputRequestStatus,
)
from models.mcp_tool_mock import REQUEST_INPUT_TOOL
from models.notification import NotificationType
from repositories.exceptions import ForeignKeyViolationError
from repositories.input_request import SqlInputRequestRepository
from repositories.tenant_bootstrap import NoTenantSessionError


async def request_input(
    title: str,
    tool_context: ToolContext,
    assignee: str | None = None,
    assignee_group_id: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Ask someone other than the person who started the run for input.

    Use this when a task needs information another person has. Call it, then
    call ``render_a2ui`` **in the same turn** with the form they should fill
    in: that form is shown as theirs, and only they can submit it. Nothing else
    links the two, so render exactly one form and nothing in between. To ask
    the person who started the run, render the form without calling this.

    The person asked can read this run's whole chat. The notification they get
    carries only ``title`` and ``description``, so say there what you need.

    Address the request to **exactly one** destination:

    * ``assignee`` -- one specific person. Discover ids with
      ``list_users(for_input=true)``.
    * ``assignee_group_id`` -- a team. Every member is notified, and the
      **first** answer settles the request. Discover ids with
      ``list_user_groups(for_input=true)``.

    Call this **once per response**: while a request is open, another is
    refused. To ask several people, ask the next one after the current one has
    answered.

    The form's result is the answer. A result of
    ``{"status": "declined", "reason": ...}`` means they cannot answer: follow
    the reason -- ask someone else, or mark the task ``failed``.

    Args:
        title: Short headline of what you need (required).
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.
        assignee: Id of the one user to ask. Mutually exclusive with
            ``assignee_group_id``.
        assignee_group_id: Id of the user group to ask. Mutually exclusive with
            ``assignee``.
        description: Optional longer explanation of what you need and why.

    Returns:
        On success ``{"input_request_id": <id>, "status": "pending"}``. On
        failure ``{"error": <message>}`` (no destination or both, one that is
        ineligible or lacks the session's access-control tag(s), an invalid
        title, an unresolved session, a consultation session, a request still
        open in this session, or a turn driven by someone other than the run's
        initiator or a super admin). When the
        current run mocks this tool nobody is asked, and the mock's response
        comes back with ``"mocked": true`` as the final answer.
    """
    if bool(assignee) == bool(assignee_group_id):
        return {
            "error": "exactly one of assignee or assignee_group_id is required: "
            "use list_users or list_user_groups with for_input=true to choose"
        }
    calling = _calling_session_id(tool_context)
    try:
        async with _repos(tool_context) as s:
            if calling is None or await is_consultation_session(
                s.db, s.tenant_id, calling
            ):
                return {"error": CONSULTATION_REFUSAL}
            # Being asked opens the run's chat to them, which is not for a
            # participant who is only sharing it to hand out.
            acting_user_id = _user_id(tool_context)
            execution = await s.execution_repo.get(s.execution_id)
            if not await _drives_as_initiator(s, execution, acting_user_id):
                return {
                    "error": "only the person who started this run can ask "
                    "someone for input: tell the user the run's initiator has "
                    "to continue it from the chat, and end your turn"
                }
            recipients = await _destination_recipients(
                s, assignee, assignee_group_id, for_input=True
            )
            if isinstance(recipients, str):
                return {"error": recipients}
            mocked = await _mocked_request(
                s,
                REQUEST_INPUT_TOOL,
                id_key="input_request_id",
                default_status=InputRequestStatus.answered.value,
                text_key="values",
            )
            if mocked is not None:
                return mocked
            try:
                data = InputRequestCreate(
                    workflow_execution_id=s.execution_id,
                    session_id=calling,
                    title=title,
                    description=description,
                    assignee=assignee or None,
                    assignee_group_id=assignee_group_id or None,
                )
                requests = SqlInputRequestRepository(s.db, tenant_id=s.tenant_id)
                request = await requests.create(data, user_id=acting_user_id)
            except (ForeignKeyViolationError, ValidationError) as exc:
                return {"error": str(exc)}
            if request is None:
                return _already_open(await requests.pending_for_session(calling))
            # Read before the notifications commit again and expire the row.
            result = {"input_request_id": request.id, "status": request.status.value}
            await _notify_recipients(
                s, recipients, NotificationType.input_request, title, description
            )
            return result
    except NoTenantSessionError:
        return {"error": _NO_SESSION}


def _already_open(request: InputRequest | None) -> dict[str, Any]:
    """Refuse a request because the session's earlier one is still open.

    Names the open one: an agent resuming a turn that was cut off may not have
    it in its history, and has to draw the form for whoever was asked.

    Args:
        request: The open request.

    Returns:
        The tool's error result.
    """
    asked = ""
    if request is not None:
        target = (
            f"user {request.assignee}"
            if request.assignee
            else f"user group {request.assignee_group_id}"
        )
        asked = f" ({request.title!r}, asked of {target})"
    return {
        "error": f"a request for input is already open in this session{asked}, "
        "so this one was not made and nobody was notified of it. Render the "
        "open request's form with render_a2ui if you have not; ask anyone else "
        "after it has been answered"
    }
