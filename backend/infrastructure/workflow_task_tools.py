"""ADK agent tools for managing the current workflow execution's WorkflowTasks.

These callables are attached to the skill-driven execution agent (see
:func:`infrastructure.agent.create_agent`) so it can iterate the run's tasks —
copied from the workflow's published templates at execute time — advancing
their status as it works. The run's task list is fixed: the agent can neither
add, remove, nor restructure tasks, only move each one through its statuses.
Bulk template registration lives in
:mod:`infrastructure.task_template_tools`, which the design agents use to write
the workflow's templates.

:func:`update_workflow_task` also carries the session's status-change rule for
the chat-driven path: the run's initiator may change any task's, a super admin
only that of a task no approval governs, and nobody else any, mirroring
:meth:`services.workflow_task.WorkflowTaskService._assert_status_change_allowed`.

:func:`wait_until` lets the agent honor a task's time requirement: it records
when the calling session is to resume, and settling the turn leaves the session
``scheduled`` until then (:mod:`services.session_settle`).

Two facts shape the implementation:

* The tools run *during* the AG-UI SSE stream, outside FastAPI's per-request
  dependency-injection scope, so each call opens its own ``AsyncSession`` on the
  module-level engine rather than receiving an injected session.
* A single ``ADKAgent`` is cached per skill and serves every session that uses
  that skill, so the tools cannot capture a specific ``workflow_execution_id`` at
  agent-creation time. Instead they resolve it at call time by mapping the ADK
  session id (the AG-UI thread id, stored on ``WorkflowExecution.session_id``)
  back to the WorkflowExecution primary key and tenant via
  :func:`repositories.tenant_bootstrap.resolve_workflow_execution_tenant` -- the
  tenant is needed to construct every repository below, since enforcement is
  applied explicitly in the repository layer rather than through a
  request-scoped mechanism these out-of-request tool calls never pass through.

Every tool returns plain JSON-serializable values (``dict``/``list``) so the LLM
can consume them, mapping repository errors to an ``{"error": ...}`` payload the
agent can react to instead of raising.
"""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from google.adk.tools.tool_context import ToolContext
from pydantic import ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure import database
from infrastructure.approval_scope import (
    active_approval_by_task,
    governing_approvals,
    may_change_governed_task_status,
)
from models.execution_session import ExecutionSessionKind
from models.notification import NotificationCreate, NotificationType
from models.user import Role, has_any_role
from models.workflow_task import (
    TaskErrorKind,
    ToolBinding,
    WorkflowTaskRead,
    WorkflowTaskStatus,
    WorkflowTaskUpdate,
)
from repositories.approval import ApprovalRepository, SqlApprovalRepository
from repositories.data_record import SqlDataRecordRepository
from repositories.data_schema import SqlDataSchemaRepository
from repositories.exceptions import (
    NotFoundError,
)
from repositories.execution_session import (
    ExecutionSessionRepository,
    SqlExecutionSessionRepository,
)
from repositories.mcp_server import SqlMCPServerRepository
from repositories.tenant_bootstrap import (
    NoTenantSessionError,
    resolve_workflow_execution_tenant,
)
from repositories.user import SqlUserRepository, UserRepository
from repositories.user_group import SqlUserGroupRepository
from repositories.workflow_execution import (
    SqlWorkflowExecutionRepository,
    WorkflowExecutionRepository,
)
from repositories.workflow_task import SqlWorkflowTaskRepository, WorkflowTaskRepository

if TYPE_CHECKING:
    # Type-only: importing any ``services`` submodule at runtime executes
    # ``services/__init__``, which pulls in ``services.workflow_execution`` ->
    # ``infrastructure.agent`` -> this module, a cycle at import time. The
    # runtime import is deferred into :func:`_scope`, the same way
    # :func:`_evaluate_completion` defers its own.
    from services.data_record import DataCollector
    from services.mcp_tool_certificate import McpToolCertificateService
    from services.notification_dispatch import NotificationDispatcher

logger = logging.getLogger(__name__)

_NO_SESSION = "no workflow execution is bound to the current run; cannot manage tasks"

#: What a consultation session's agent is told when it tries to change the run.
CONSULTATION_REFUSAL = (
    "this is a consultation session: it only answers questions while the run "
    "waits on someone, and cannot change tasks, ask for input, schedule "
    "itself, or write files. Answer from what you can look up, and leave the "
    "work to the session that is waiting."
)


async def is_consultation_session(
    db: AsyncSession, tenant_id: str, session_id: str | None
) -> bool:
    """Return whether ``session_id`` is a consultation session of its run.

    Args:
        db: Database session to read the row with.
        tenant_id: Tenant the run belongs to.
        session_id: The ADK session a tool is called from.

    Returns:
        ``True`` for a consultation session, ``False`` for any other session
        and for an unknown one.
    """
    if session_id is None:
        return False
    row = await SqlExecutionSessionRepository(db, tenant_id=tenant_id).get(session_id)
    return row is not None and row.kind is ExecutionSessionKind.consultation


#: Upper bound on how many of a run's tasks the status guard reads when working
#: out which approval governs the one being advanced. Mirrors
#: ``infrastructure.approval_tools._MAX_TASKS`` and
#: ``infrastructure.mcp_policies._MAX_TASKS``.
_MAX_TASKS = 1000

#: ``RunAgentInput.state`` key carrying the effective (impersonation-aware)
#: caller actually driving the current turn, stamped in by
#: ``infrastructure.agent.with_user_id`` -- as opposed to the ADK session's
#: ``user_id``, which stays pinned to a shared session's fixed owner (an
#: execution's initiator, or a workflow's design-session creator) for the
#: session's whole life. The ``temp:`` prefix
#: (``google.adk.sessions.state.State.TEMP_PREFIX``) makes ag-ui-adk keep it
#: out of the session's persisted state, so it never leaks into another
#: participant's later turn on the same shared session. Read by :func:`_user_id`
#: below, and (via that helper) by every write tool in this module and in
#: ``approval_tools.py``/``task_template_tools.py``.
ACTING_USER_STATE_KEY = "temp:actingUserId"


@dataclass
class _Scope:
    """Per-tool-call resolved WorkflowExecution id, tenant id, and scoped repos."""

    execution_id: str
    tenant_id: str
    execution_repo: WorkflowExecutionRepository
    task_repo: WorkflowTaskRepository
    #: The run's ADK sessions, which newly runnable tasks are assigned to.
    session_repo: ExecutionSessionRepository
    #: The run's approvals, so :func:`update_workflow_task` can tell whether one
    #: governs a task before letting a super admin advance it.
    approval_repo: ApprovalRepository
    certificates: "McpToolCertificateService"
    # Quoted so the dataclass does not evaluate the name at class-creation
    # time -- it only exists under TYPE_CHECKING (see the import above).
    notifications: "NotificationDispatcher"
    #: Not tenant scoped -- ``User`` is not a ``TenantScoped`` entity; the status
    #: guard checks the acting user's roles itself.
    user_repo: UserRepository
    #: What the run's tasks collect, and what they have collected so far.
    collector: "DataCollector"
    #: Commits what a repository leaves to its caller to commit.
    commit: Callable[[], Awaitable[None]]

    async def is_consultation(self, session_id: str | None) -> bool:
        """Return whether ``session_id`` is a consultation session of this run."""
        if session_id is None:
            return False
        row = await self.session_repo.get(session_id)
        return row is not None and row.kind is ExecutionSessionKind.consultation


async def _resolve_scope(
    tool_context: ToolContext, db: AsyncSession
) -> tuple[str, str]:
    """Resolve the current run's ``(workflow_execution_id, tenant_id)``.

    Reads the ADK session id from ``tool_context.session.id`` and maps it to
    the owning WorkflowExecution's primary key and tenant -- the foreign key
    target for WorkflowTask records, and the trust anchor every repository
    built for this call is scoped to.

    Args:
        tool_context: The ADK tool context for the current invocation.
        db: The database session to resolve against.

    Returns:
        A ``(workflow_execution_id, tenant_id)`` tuple.

    Raises:
        NoTenantSessionError: If the session id is missing or no
            WorkflowExecution matches it.
    """
    session = getattr(tool_context, "session", None)
    session_id = getattr(session, "id", None)
    resolved = (
        await resolve_workflow_execution_tenant(db, session_id) if session_id else None
    )
    if resolved is None:
        raise NoTenantSessionError()
    return resolved


@asynccontextmanager
async def _repos(tool_context: ToolContext) -> AsyncIterator[_Scope]:
    """Open a database session and yield the resolved scope and its repositories.

    Opens a fresh ``AsyncSession`` on the module-level engine (the tools run
    outside FastAPI's request scope), resolves the current run's
    WorkflowExecution id and tenant id, and wires a WorkflowExecution repository, a
    WorkflowTask repository, and a notification dispatcher to it, all scoped
    to the resolved tenant. The engine is referenced through the ``database``
    module so tests can monkeypatch ``database.engine``.

    The dispatcher's import is deferred to call time for the same reason
    :func:`_evaluate_completion` defers its own: reaching into ``services`` at
    module import time closes a cycle back through ``infrastructure.agent``.

    Args:
        tool_context: The ADK tool context for the current invocation.

    Yields:
        The resolved :class:`_Scope`.

    Raises:
        NoTenantSessionError: If no WorkflowExecution is bound to the current run.
    """
    from services.data_record import DataCollector
    from services.mcp_tool_certificate import build_mcp_tool_certificate_service
    from services.notification_dispatch import build_notification_dispatcher

    async with AsyncSession(database.engine) as db:
        execution_id, tenant_id = await _resolve_scope(tool_context, db)
        execution_repo = SqlWorkflowExecutionRepository(db, tenant_id=tenant_id)
        user_repo = SqlUserRepository(db)
        group_repo = SqlUserGroupRepository(db, user_repo, tenant_id=tenant_id)
        task_repo = SqlWorkflowTaskRepository(
            db,
            execution_repo,
            SqlMCPServerRepository(db, tenant_id=tenant_id),
            tenant_id=tenant_id,
        )
        yield _Scope(
            execution_id=execution_id,
            tenant_id=tenant_id,
            execution_repo=execution_repo,
            task_repo=task_repo,
            session_repo=SqlExecutionSessionRepository(db, tenant_id=tenant_id),
            approval_repo=SqlApprovalRepository(
                db, execution_repo, group_repo, tenant_id=tenant_id
            ),
            certificates=build_mcp_tool_certificate_service(db, tenant_id=tenant_id),
            notifications=build_notification_dispatcher(db, tenant_id=tenant_id),
            user_repo=user_repo,
            collector=DataCollector(
                SqlDataRecordRepository(db, tenant_id=tenant_id),
                SqlDataSchemaRepository(db, tenant_id=tenant_id),
                task_repo,
            ),
            commit=db.commit,
        )


def _user_id(tool_context: ToolContext) -> str:
    """Return the acting caller's user id for audit fields.

    Prefers the per-turn acting user stamped into session state by the router
    (see :data:`ACTING_USER_STATE_KEY`) -- impersonation-aware, since it comes
    from ``CurrentUserDep`` -- falling back to the ADK session's fixed owner id
    (``tool_context.user_id``) when absent, e.g. the unattended initial-design
    background run, which never goes through ``with_user_id``'s
    ``acting_user_id`` parameter. Defaults to ``"user"`` if neither is set.
    """
    state = getattr(tool_context, "state", None)
    acting = state.get(ACTING_USER_STATE_KEY) if state is not None else None
    if acting:
        return str(acting)
    return getattr(tool_context, "user_id", None) or "user"


async def _notify(
    execution_repo: WorkflowExecutionRepository,
    notifications: "NotificationDispatcher",
    execution_id: str,
    notification_type: NotificationType,
    title: str,
    body: str | None = None,
    recipient: str | None = None,
    params: dict[str, Any] | None = None,
) -> None:
    """Create a notification addressed to ``recipient`` (default: the execution initiator).

    When ``recipient`` is omitted the notification is addressed to the session's
    ``created_by`` (the real user who started the session); pass ``recipient`` to
    target a different user, such as an approval request's designated approver.
    The audit user is always the session's ``created_by``, which keeps the
    ``created_by`` foreign key valid even though the tool's own ``tool_context``
    user id may be a placeholder. Notification creation is best-effort: any failure
    is logged and swallowed so a notification problem never breaks the task
    operation that triggered it.

    Args:
        execution_repo: Repository used to resolve the session and its owner.
        notifications: Dispatcher that persists the notification and, when a
            relay is configured, emails it to the recipient.
        execution_id: Primary key of the workflow execution the notification concerns.
        notification_type: The kind of event being announced.
        title: Short headline shown in the notification panel.
        body: Optional longer description.
        recipient: User id to address the notification to; defaults to the
            execution initiator when ``None``.
        params: Values the web UI fills into the translation of this type's
            fixed wording; see :class:`models.notification.NotificationCreate`.
    """
    try:
        execution = await execution_repo.get(execution_id)
        if execution is None:
            return
        data = NotificationCreate(
            user_id=recipient or execution.created_by,
            type=notification_type,
            title=title,
            body=body,
            params=params,
            workflow_execution_id=execution_id,
        )
        await notifications.create(data, user_id=execution.created_by)
    except Exception:
        logger.exception(
            "failed to create %s notification for workflow execution %s",
            notification_type,
            execution_id,
        )


async def _evaluate_completion(scope: _Scope, acting_user_id: str) -> None:
    """Re-run the shared run-completion bookkeeping after a task write.

    The import is deferred to call time on purpose. ``evaluate_completion``
    lives in the service layer, where the rule belongs, and importing any
    ``services`` submodule executes ``services/__init__``, which pulls in
    ``services.workflow_execution`` -> ``infrastructure.agent`` -> this module:
    a cycle at import time. Resolving it here, once the modules are loaded,
    keeps the rule in its proper layer instead of duplicating it down here.

    Args:
        scope: The current tool call's resolved run and repositories.
        acting_user_id: The caller driving this turn, recorded on the
            ``updated_by`` of any task the shared rule skips as a blocked
            dependent of a failed one.
    """
    from services.workflow_execution_completion import evaluate_completion

    await evaluate_completion(
        executions=scope.execution_repo,
        tasks=scope.task_repo,
        sessions=scope.session_repo,
        notifications=scope.notifications,
        execution_id=scope.execution_id,
        acting_user_id=acting_user_id,
    )


async def _settle_certificate(
    scope: _Scope, task: WorkflowTaskRead, user_id: str
) -> None:
    """Bring the task's tool certificate in line with the status it now has.

    The counterpart of
    :meth:`services.workflow_task.WorkflowTaskService._settle_certificate`,
    which only covers the REST path. The execution agent drives a run's statuses
    through :func:`update_workflow_task` instead, so without this a normal run's
    tasks would never be granted a certificate at all -- and every MCP call they
    made would be refused.

    Best-effort, unlike the service's version. The status write has already
    committed by the time this runs, so raising here would report a failure for
    a write that succeeded and could derail the run. A failure to *issue* leaves
    the task unable to call its tools, which the denial message explains and the
    agent can recover from by starting the task again; a failure to *revoke*
    costs nothing the gate depends on, since a finished task is no longer
    ``in_progress`` and ``InProgressToolBindingPolicy`` already refuses its
    calls.

    Args:
        scope: The current tool call's resolved run and services.
        task: The task as it stands after the write.
        user_id: The acting user, recorded on the certificate's audit fields.
    """
    try:
        execution = await scope.execution_repo.get(scope.execution_id)
        if execution is not None:
            await scope.certificates.issue_for_started_task(
                task, execution, user_id=user_id
            )
        await scope.certificates.revoke_if_task_finished(task, user_id=user_id)
    except Exception:
        logger.exception(
            "failed to settle the MCP tool certificate of task %s", task.id
        )


def _calling_session_id(tool_context: ToolContext) -> str | None:
    """Return the ADK session id the tool is being called from, or ``None``."""
    session = getattr(tool_context, "session", None)
    session_id = getattr(session, "id", None)
    return session_id if isinstance(session_id, str) else None


def _task_to_dict(
    task: WorkflowTaskRead, calling_session_id: str | None = None
) -> dict[str, Any]:
    """Convert a WorkflowTaskRead into a plain dict the LLM can consume.

    ``assigned_to_you`` tells the model which tasks are its own to work: the
    server assigns each runnable task to one session of the run, and only that
    session may advance it.

    Args:
        task: The task to convert.
        calling_session_id: The ADK session of the agent reading the task.

    Returns:
        The task as plain JSON-serializable values.
    """
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "status": task.status.value,
        "session_id": task.session_id,
        "assigned_to_you": (
            task.session_id is not None and task.session_id == calling_session_id
        ),
        "error_kind": task.error_kind.value if task.error_kind else None,
        "error_message": task.error_message,
        "depends_on_ids": list(task.depends_on_ids),
        "tool_bindings": [_binding_to_dict(b) for b in task.tool_bindings],
    }


async def _finish_data(s: _Scope, task: WorkflowTaskRead, user_id: str) -> str | None:
    """Tell what a task still has to collect, or finish its data if nothing."""
    if task.data_schema_id is None:
        return None
    execution = await s.execution_repo.get(s.execution_id)
    return await s.collector.finish(
        task, execution.tool_mocks if execution else [], user_id=user_id
    )


async def _describe_tasks(
    s: _Scope, tasks: Sequence[WorkflowTaskRead], calling_session_id: str | None
) -> list[dict[str, Any]]:
    """Convert tasks into dicts, with a ``data_schema`` where one collects data.

    Args:
        s: The current tool call's scope.
        tasks: The tasks.
        calling_session_id: The ADK session of the agent reading them.

    Returns:
        A :func:`_task_to_dict` each, in order. ``data_schema`` is what
        :meth:`services.data_record.DataCollector.describe` says.
    """
    data = await s.collector.describe(s.execution_id, tasks)
    return [
        _task_to_dict(t, calling_session_id)
        | ({"data_schema": data[t.id]} if t.id in data else {})
        for t in tasks
    ]


def _binding_to_dict(binding: ToolBinding) -> dict[str, Any]:
    """Convert a ToolBinding into the dict :func:`_parse_tool_bindings` reads."""
    return {
        "server_id": binding.mcp_server_id,
        **binding.model_dump(exclude={"mcp_server_id"}),
    }


def _parse_tool_bindings(raw: object) -> list[ToolBinding] | None:
    """Coerce ``[{"server_id", "tool_name"}, ...]`` into ToolBindings, or ``None``.

    ``requires_input_approval`` is optional and defaults to ``True``, the safe
    reading: a binding written without an opinion is one whose arguments an
    approver still bounds. ``elicits`` and ``callable_from_forms`` are optional
    and default to ``False``; a tool cannot have both.

    Args:
        raw: The model-supplied tool list to validate.

    Returns:
        The parsed bindings, or ``None`` when ``raw`` is not a list of objects
        with non-empty string ``server_id`` and ``tool_name`` fields and, where
        present, booleans ``requires_input_approval``, ``elicits`` and
        ``callable_from_forms``, the last two not both true.
    """
    if not isinstance(raw, list):
        return None
    bindings: list[ToolBinding] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        server_id = entry.get("server_id")
        if not isinstance(server_id, str) or not server_id:
            return None
        try:
            # Strict: a flag written as a string is a mistake, not a boolean.
            bindings.append(
                ToolBinding.model_validate(
                    {**entry, "mcp_server_id": server_id}, strict=True
                )
            )
        except ValidationError:
            return None
    return bindings


def _invalid_tools_error(label: str) -> dict[str, Any]:
    """Build the error payload for a malformed tools/tool_bindings argument."""
    return {
        "error": f"{label} must be a list of "
        '{"server_id": <registered MCP server id>, "tool_name": <tool name>, '
        '"requires_input_approval": <true|false, optional, default true>, '
        '"elicits": <true|false, optional, default false>, '
        '"callable_from_forms": <true|false, optional, default false, never '
        "together with elicits>} objects"
    }


def _parse_status(status: str | None) -> WorkflowTaskStatus | None:
    """Coerce a status string to a WorkflowTaskStatus, or ``None`` if invalid/absent."""
    if status is None:
        return None
    try:
        return WorkflowTaskStatus(status)
    except ValueError:
        return None


def _invalid_status_error(status: str) -> dict[str, Any]:
    """Build the error payload for an unrecognized status value."""
    valid = ", ".join(s.value for s in WorkflowTaskStatus)
    return {"error": f"invalid status {status!r}; must be one of: {valid}"}


def _parse_error_kind(error_kind: str | None) -> TaskErrorKind | None:
    """Coerce a failure-cause string to a TaskErrorKind, or ``None`` if invalid/absent."""
    if error_kind is None:
        return None
    try:
        return TaskErrorKind(error_kind)
    except ValueError:
        return None


def _invalid_error_kind_error(error_kind: str) -> dict[str, Any]:
    """Build the error payload for an unrecognized error_kind value."""
    valid = ", ".join(k.value for k in TaskErrorKind)
    return {"error": f"invalid error_kind {error_kind!r}; must be one of: {valid}"}


def _not_in_session_error(task_id: str) -> dict[str, Any]:
    """Build the error payload for a task absent from the current session."""
    return {"error": f"WorkflowTask {task_id!r} not found in the current session"}


def _topo_sort(keys: list[str], by_key: dict[str, dict[str, Any]]) -> list[str] | None:
    """Return the batch keys in dependency order, or ``None`` if a cycle exists.

    Uses Kahn's algorithm, seeding the queue in the caller's original key order
    so the result is stable.

    Args:
        keys: The task keys in their declared order.
        by_key: Mapping of key to its task entry (whose ``depends_on`` lists
            other keys it depends on).

    Returns:
        A list of keys with every dependency preceding its dependents, or
        ``None`` if the dependency graph contains a cycle.
    """
    indegree: dict[str, int] = {k: 0 for k in keys}
    dependents: dict[str, list[str]] = {k: [] for k in keys}
    for key in keys:
        for dep in by_key[key].get("depends_on") or []:
            dependents[dep].append(key)
            indegree[key] += 1
    queue = [k for k in keys if indegree[k] == 0]
    order: list[str] = []
    while queue:
        node = queue.pop(0)
        order.append(node)
        for child in dependents[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    return order if len(order) == len(keys) else None


async def list_workflow_tasks(tool_context: ToolContext) -> dict[str, Any]:
    """List all WorkflowTasks in the current session, in creation order.

    Call this to decide what to do next: work the ``pending`` task marked
    ``assigned_to_you``. The server assigns each task to one session of the run
    once its dependencies are ``completed``; a task assigned elsewhere, or not
    assigned yet, is not yours to start. When several are assigned to you, the
    one appearing first in this list was created first.

    Args:
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.

    Returns:
        ``{"tasks": [{"id", "title", "description", "status", "session_id",
        "assigned_to_you", "depends_on_ids", "tool_bindings"}, ...]}`` ordered
        by creation time, or ``{"error": <message>}`` if the session cannot be
        resolved.
    """
    calling = _calling_session_id(tool_context)
    try:
        async with _repos(tool_context) as s:
            tasks = await s.task_repo.list(
                limit=1000, offset=0, workflow_execution_id=s.execution_id
            )
            return {"tasks": await _describe_tasks(s, tasks, calling)}
    except NoTenantSessionError:
        return {"error": _NO_SESSION}


async def get_workflow_task(task_id: str, tool_context: ToolContext) -> dict[str, Any]:
    """Fetch a single WorkflowTask from the current session.

    Args:
        task_id: Id of the task to fetch.
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.

    Returns:
        The task dict, or ``{"error": <message>}`` if the session cannot be
        resolved or the task does not belong to it.
    """
    try:
        async with _repos(tool_context) as s:
            task = await s.task_repo.get(task_id)
            if task is None or task.workflow_execution_id != s.execution_id:
                return _not_in_session_error(task_id)
            (described,) = await _describe_tasks(
                s, [task], _calling_session_id(tool_context)
            )
            return described
    except NoTenantSessionError:
        return {"error": _NO_SESSION}


async def _status_change_denied_reason(
    s: _Scope, task: WorkflowTaskRead, acting_user_id: str
) -> str | None:
    """Return why ``acting_user_id`` may not change ``task``'s status, or ``None``.

    The chat-driven counterpart of
    :meth:`services.workflow_task.WorkflowTaskService._assert_status_change_allowed`.
    The human driving this turn already passed
    ``WorkflowExecutionAccessPolicy.assert_access`` when they sent their message,
    so they are the run's initiator or a super admin. This narrows the latter: a
    super admin may not advance a task an approval governs (the task it names,
    and every task downstream of it up to the next approval --
    :func:`infrastructure.approval_scope.governing_approvals`). A turn a decision
    resumes acts as the initiator, so it passes here too.

    Args:
        s: The current tool call's resolved run and repositories.
        task: The task whose status the agent is about to change.
        acting_user_id: The user driving this turn (see :func:`_user_id`).

    Returns:
        An error message for the model, or ``None`` when the change is allowed.
    """
    execution = await s.execution_repo.get(s.execution_id)
    initiator_id = execution.initiator_id if execution is not None else ""
    if acting_user_id == initiator_id:
        return None
    user = await s.user_repo.get(acting_user_id)
    tasks = await s.task_repo.list(
        limit=_MAX_TASKS, offset=0, workflow_execution_id=s.execution_id
    )
    approvals = await s.approval_repo.list_for_execution(s.execution_id)
    governing = governing_approvals(tasks, active_approval_by_task(approvals))
    if may_change_governed_task_status(
        caller_id=acting_user_id,
        initiator_id=initiator_id,
        caller_is_super_admin=(
            user is not None and has_any_role(user.roles, Role.super_admin)
        ),
        governed=bool(governing.get(task.id)),
    ):
        return None
    return (
        f"only the person who started the run can have task {task.id!r} advanced; "
        "tell the user so and end your turn"
    )


def _assigned_elsewhere_error(task_id: str) -> str:
    """Build the error text for a task another session of the run is working."""
    return (
        f"task {task_id!r} is assigned to another session of this run; "
        "work only the tasks list_workflow_tasks marks assigned_to_you"
    )


async def _session_denied_reason(
    s: _Scope,
    task: WorkflowTaskRead,
    calling_session_id: str | None,
    new_status: WorkflowTaskStatus,
    acting_user_id: str,
) -> str | None:
    """Return why the calling session may not move ``task`` to ``new_status``, or ``None``.

    A task belongs to the one session the server assigned it to
    (:mod:`services.execution_branching`), so another session of the run is
    refused. Starting a task additionally needs every dependency ``completed``.
    A task nobody has been assigned yet is claimed for the calling session as
    it starts -- atomically, so two sessions starting it at once cannot both win.

    Args:
        s: The current tool call's resolved run and repositories.
        task: The task as it stands before the change.
        calling_session_id: The ADK session the tool is called from.
        new_status: The status the agent asked for.
        acting_user_id: Recorded on the task's ``updated_by`` if it is claimed.

    Returns:
        An error message for the model, or ``None`` when the change may proceed.
    """
    if task.session_id not in (None, calling_session_id):
        return _assigned_elsewhere_error(task.id)
    if new_status != WorkflowTaskStatus.in_progress:
        return None
    run_tasks = await s.task_repo.list(
        limit=_MAX_TASKS, offset=0, workflow_execution_id=s.execution_id
    )
    status_by_id = {t.id: t.status for t in run_tasks}
    unfinished = [
        dep_id
        for dep_id in task.depends_on_ids
        if status_by_id.get(dep_id) != WorkflowTaskStatus.completed
    ]
    if unfinished:
        return (
            f"task {task.id!r} cannot start before its dependencies are completed; "
            f"still unfinished: {', '.join(unfinished)}"
        )
    if task.session_id is None and calling_session_id is not None:
        execution = await s.execution_repo.get(s.execution_id)
        if execution is not None and execution.session_id == calling_session_id:
            # A run created before sessions were recorded has no main-session
            # row yet, and the claim below needs one to point at.
            await s.session_repo.ensure_main(
                execution_id=s.execution_id,
                session_id=calling_session_id,
                user_id=acting_user_id,
            )
        if not await s.task_repo.claim(
            task.id, calling_session_id, user_id=acting_user_id
        ):
            return _assigned_elsewhere_error(task.id)
    return None


async def _hold_for_initiator(
    s: _Scope,
    task: WorkflowTaskRead,
    calling_session_id: str | None,
    acting_user_id: str,
) -> bool:
    """Hold back a task whose tool asks the initiator, unless they drove this turn.

    A bound tool marked ``elicits`` stops mid-call to ask the run's initiator
    something. Starting it on a turn nobody is watching would leave the call
    waiting for someone to notice. So the task starts only on a turn the
    initiator drove from the chat -- a message they sent, which the resume
    button on the session screen is. Otherwise the session records the task,
    which leaves it ``waiting_for_initiator`` once the turn settles
    (:mod:`services.session_settle`), and the initiator is notified.

    Args:
        s: The current tool call's resolved run and repositories.
        task: The task about to start.
        calling_session_id: The ADK session the tool is called from.
        acting_user_id: Recorded on the session's ``updated_by``.

    Returns:
        ``True`` when the task was held back and must not start yet.
    """
    if calling_session_id is None or not any(b.elicits for b in task.tool_bindings):
        return False
    execution = await s.execution_repo.get(s.execution_id)
    row = await s.session_repo.get(calling_session_id)
    if execution is None or row is None:
        return False
    initiator_id = execution.initiator_id
    turn_input = row.pending_input or {}
    if (
        turn_input.get("kind") == "message"
        and turn_input.get("acting_user_id") == initiator_id
    ):
        return False
    await s.session_repo.set_initiator_task(
        calling_session_id, task.id, user_id=acting_user_id
    )
    await _notify(
        s.execution_repo,
        s.notifications,
        s.execution_id,
        NotificationType.elicitation_request,
        f"Task “{task.title}” needs you",
        "It will ask you questions while it runs. Open the run's chat and "
        "resume it when you are ready to answer.",
        recipient=initiator_id,
        params={"taskTitle": task.title},
    )
    return True


async def update_workflow_task(
    task_id: str,
    tool_context: ToolContext,
    status: str | None = None,
    error_kind: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    """Advance a WorkflowTask's status in the current session.

    Status is the only task field the execution agent may change: the run's
    task list is fixed at execute time (copied from the workflow's published
    templates), so titles, descriptions, dependencies, and tool bindings cannot
    be edited from a run.

    Use ``status`` to drive the lifecycle (``pending`` -> ``in_progress`` ->
    ``completed``/``failed``/``skipped``): mark a task ``in_progress`` before
    working on it and ``completed``/``failed`` afterwards. Marking it
    ``in_progress`` is what grants it permission to call the MCP tools bound to
    it. Whenever you set ``status`` to "failed", also pass ``error_kind`` and
    ``error_message`` so the failure can be triaged later.

    Only the tasks assigned to you (``assigned_to_you`` in
    ``list_workflow_tasks``) may be changed; a task another session of the run
    is working is refused, and a consultation session may change none. A task cannot be set ``in_progress`` until every
    task in its ``depends_on_ids`` is ``completed``.

    A task binding a tool marked ``elicits`` -- one that asks the person who
    started the run questions mid-call -- starts only on a turn that person
    drove from the chat. On any other turn the start is answered with
    ``{"waiting_for_initiator": <task id>, "message"}``: the task stays
    ``pending``, the person is notified, and the session waits for them to
    resume it. End the turn then.

    When the person driving this turn did not start the run, a status change is
    refused for a task an approval governs -- the task an approval names and the
    steps downstream of it up to the next approval. The initiator has to drive
    those steps.

    Args:
        task_id: Id of the task to update.
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.
        status: New status. One of "pending", "in_progress", "completed",
            "failed", "skipped".
        error_kind: Why the task failed. Set this together with
            ``status="failed"``. Must be exactly one of these seven values:
            "api_error" (an external API or MCP tool returned an error
            response), "timeout" (a call did not return within its time limit),
            "script_error" (the skill's own code raised an unhandled
            exception), "invalid_input" (the data the task was given was
            malformed or incomplete), "permission_denied" (you lacked the
            credentials or authorization to proceed), "rejected" (a human
            rejected the task's approval request), or "other" (none of the
            above — explain in ``error_message``).
        error_message: One-sentence description of the failure, up to 1000
            characters. Include the concrete detail ``error_kind`` cannot carry,
            such as the tool or endpoint that failed and what it reported.

    Returns:
        The updated task dict, or ``{"error": <message>}`` on an invalid status
        or error kind, unknown task, cross-session task, unresolved session, a
        task assigned to another session, a start before the dependencies are
        completed, or a status change the acting user is not allowed to make;
        or ``{"waiting_for_initiator", "message"}`` for a start held back for
        the run's initiator.
    """
    status_enum = _parse_status(status)
    if status is not None and status_enum is None:
        return _invalid_status_error(status)
    error_kind_enum = _parse_error_kind(error_kind)
    if error_kind is not None and error_kind_enum is None:
        return _invalid_error_kind_error(error_kind)
    try:
        async with _repos(tool_context) as s:
            calling = _calling_session_id(tool_context)
            if await s.is_consultation(calling):
                return {"error": CONSULTATION_REFUSAL}
            existing = await s.task_repo.get(task_id)
            if existing is None or existing.workflow_execution_id != s.execution_id:
                return _not_in_session_error(task_id)
            fields: dict[str, Any] = {}
            if status_enum is not None:
                fields["status"] = status_enum
            if error_kind_enum is not None:
                fields["error_kind"] = error_kind_enum
            if error_message is not None:
                fields["error_message"] = error_message
            acting_user_id = _user_id(tool_context)
            if status_enum is not None and status_enum != existing.status:
                denied = await _session_denied_reason(
                    s, existing, calling, status_enum, acting_user_id
                ) or await _status_change_denied_reason(s, existing, acting_user_id)
                if denied is not None:
                    return {"error": denied}
                if status_enum is WorkflowTaskStatus.completed:
                    missing = await _finish_data(s, existing, acting_user_id)
                    if missing is not None:
                        return {
                            "error": f"the task's data is not complete: {missing}. "
                            "If it cannot be had, mark the task failed or skipped"
                        }
                if status_enum is WorkflowTaskStatus.in_progress and (
                    await _hold_for_initiator(s, existing, calling, acting_user_id)
                ):
                    return {
                        "waiting_for_initiator": task_id,
                        "message": "This task asks the person who started the run "
                        "questions while it runs, so it starts only once they "
                        "resume this session from the chat. They have been "
                        "notified. End your turn now.",
                    }
            elif existing.session_id not in (None, calling):
                return {"error": _assigned_elsewhere_error(task_id)}
            try:
                task = await s.task_repo.update(
                    task_id,
                    WorkflowTaskUpdate(**fields),
                    user_id=acting_user_id,
                )
            except NotFoundError:
                return _not_in_session_error(task_id)
            # A task that just started needs a tool certificate; one that
            # just finished no longer needs the certificate it had.
            await _settle_certificate(s, task, acting_user_id)
            await _evaluate_completion(s, acting_user_id)
            (described,) = await _describe_tasks(s, [task], calling)
            return described
    except NoTenantSessionError:
        return {"error": _NO_SESSION}


async def record_tool_result(
    task_id: str,
    server_id: str,
    tool_name: str,
    fields: dict[str, Any],
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Store values of a tool's result as data the task collects.

    For the fields of the task's ``data_schema`` whose ``filled_by`` is ``tool``.
    You say where each value is, not the value: it is copied from your last
    ``call_mcp_tool`` of that tool, which must have succeeded and been made since
    the task was set ``in_progress``. Call this in a response after the one that
    called the tool.

    Args:
        task_id: Id of the task, which must be ``in_progress``.
        server_id: Id of the MCP server the tool was called on.
        tool_name: The tool that was called.
        fields: By field key, a JSON Pointer into the ``result`` that
            ``call_mcp_tool`` returned, such as
            ``{"instance_id": "/structured/Instances/0/InstanceId"}`` or, for a
            tool that answered with text, ``"/content/0"``. Where the text is
            JSON, the pointer goes on into it: ``"/content/0/InstanceId"``.
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.

    Returns:
        ``{"recorded": {<field key>: <value>}}``, or ``{"error": <message>}`` when
        the task is not yours or not in progress, the tool has not been called for
        it or its last call failed, or a pointer does not lead to a value that fits
        its field. Nothing is stored then.
    """
    try:
        async with _repos(tool_context) as s:
            calling = _calling_session_id(tool_context)
            if await s.is_consultation(calling):
                return {"error": CONSULTATION_REFUSAL}
            task = await s.task_repo.get(task_id)
            if task is None or task.workflow_execution_id != s.execution_id:
                return _not_in_session_error(task_id)
            if task.session_id != calling:
                return {"error": _assigned_elsewhere_error(task_id)}
            if task.status is not WorkflowTaskStatus.in_progress:
                return {"error": f"task {task_id!r} is not in_progress"}
            values, errors = await s.collector.store_tool_result(
                task,
                getattr(tool_context.session, "events", None) or [],
                server_id,
                tool_name,
                fields,
                user_id=_user_id(tool_context),
            )
            if errors:
                return {"error": "; ".join(errors)}
            await s.commit()
            return {"recorded": values}
    except NoTenantSessionError:
        return {"error": _NO_SESSION}


async def wait_until(resume_at: str, tool_context: ToolContext) -> dict[str, Any]:
    """Pause this session until ``resume_at``; the server resumes it then.

    Call this when a task must not run before a certain time and that time has
    not come yet: leave the task ``pending``, call this, say when you will
    continue, and end your turn. The session shows as ``scheduled`` until then,
    and the server starts a new turn at that time. A message someone sends in
    the meantime resumes it early.

    Args:
        resume_at: When to resume, as an ISO 8601 date-time such as
            ``2026-10-04T09:00:00+09:00``. Without an offset it is read in the
            local time zone shown under "Current time" in your context.
        tool_context: Injected by ADK; identifies the current session. Not shown
            to the model.

    Returns:
        ``{"resume_at", "message"}`` once scheduled, or ``{"error": <message>}``
        when the time cannot be read, has already passed, or the session cannot
        be resolved.
    """
    try:
        at = datetime.fromisoformat(resume_at)
    except ValueError:
        return {"error": f"cannot read {resume_at!r} as an ISO 8601 date-time"}
    if at.tzinfo is None:
        at = at.replace(tzinfo=ZoneInfo(get_settings().timezone))
    at = at.astimezone(UTC)
    now = datetime.now(UTC)
    if at <= now:
        return {
            "error": "that time has already passed; continue the task now",
            "now": now.isoformat(timespec="seconds"),
        }
    calling = _calling_session_id(tool_context)
    try:
        async with _repos(tool_context) as s:
            if calling is None:
                return {"error": _NO_SESSION}
            if await s.is_consultation(calling):
                return {"error": CONSULTATION_REFUSAL}
            await s.session_repo.set_resume_at(
                calling, at, user_id=_user_id(tool_context)
            )
    except NoTenantSessionError:
        return {"error": _NO_SESSION}
    return {
        "resume_at": at.isoformat(timespec="seconds"),
        "message": "End your turn now; the server resumes this session at that time.",
    }
