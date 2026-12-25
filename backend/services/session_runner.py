"""The server side of a workflow session: runs the turns no browser is driving.

A run no longer depends on someone keeping its chat open. Its kickoff, its
resumption once an approval is decided -- from the chat or from the approvals
list -- or a form addressed to someone is answered, and its resumption once a time its agent waited for has come
(``scheduled``) are queued on the session (:mod:`services.session_queue`) and run here,
in the API process, by one dispatcher per process.

Each turn runs under the session's run lock -- the same cross-process lock a
browser-driven turn takes -- tried without waiting: a session another replica
(or a browser) is already running is skipped, and a ``running`` session whose
lock turns out to be free belongs to a process that died mid-turn, and is
resumed with a prompt telling the agent so.

A server-driven turn acts as the run's initiator, whoever queued it. What it
adds to the chat is attributed to the input's sender -- the approver, for a
decision -- so the chat still shows who decided.

A workflow's design session is run here too (``kind`` ``design``): its
generation run, queued by "Generate workflow", and every message a developer
sends it afterwards. Its ADK session and run lock are keyed by the workflow's
owner, and each turn acts with the authority of whoever sent its input.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from contextlib import aclosing
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import anyio
from ag_ui.core import BaseEvent, Context, EventType, RunAgentInput, RunErrorEvent
from ag_ui_adk import ADKAgent
from google.adk.sessions import BaseSessionService
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure import database
from infrastructure.agent import (
    AgentKind,
    AgentRegistry,
    tenant_app_name,
    with_user_id,
)
from infrastructure.client_tools import (
    RENDER_A2UI_TOOL_NAME,
    RENDER_APPROVAL_TOOL_NAME,
    a2ui_context,
    client_tools,
)
from infrastructure.data_collection import collection_task_id
from infrastructure.llm_settings import LlmSettingsResolver
from infrastructure.locks import LockNotAcquiredError, advisory_lock, agent_run_key
from infrastructure.secret_cipher import get_secret_cipher
from infrastructure.session_fork import fork_adk_session
from infrastructure.skill_manager import SkillManager
from infrastructure.turn_context import (
    BRANCH_REPORTS,
    CURRENT_TIME,
    INPUT_REQUEST,
    SESSION_FILES,
)
from models.execution_session import (
    ExecutionSession,
    ExecutionSessionKind,
    ExecutionSessionStatus,
)
from models.message_meta import MessageScope
from models.workflow import Workflow, WorkflowStatus
from models.workflow_execution import WorkflowExecution
from repositories.agent_skill import SqlAgentSkillRepository
from repositories.approval import SqlApprovalRepository
from repositories.data_record import SqlDataRecordRepository
from repositories.data_schema import SqlDataSchemaRepository
from repositories.effective_roles import SqlEffectiveRoleRepository
from repositories.exceptions import LlmNotConfiguredError
from repositories.execution_session import SqlExecutionSessionRepository
from repositories.execution_session_queue import due_sessions
from repositories.input_request import SqlInputRequestRepository
from repositories.mcp_server import SqlMCPServerRepository
from repositories.mcp_tool_invocation import SqlMcpToolInvocationRepository
from repositories.message_meta import SqlMessageMetaRepository
from repositories.session_stream import SessionStreamRepository
from repositories.user import SqlUserRepository
from repositories.user_group import SqlUserGroupRepository
from repositories.workflow import SqlWorkflowRepository
from repositories.workflow_execution import SqlWorkflowExecutionRepository
from repositories.workflow_task import SqlWorkflowTaskRepository
from services import session_attribution
from services.approver_groups import ApproverGroupResolver
from services.data_record import DataCollector
from services.session_file import build_session_file_store, describe_session_files
from services.session_inputs import (
    DESIGN_RECOVERY_PROMPT,
    RECOVERY_PROMPT,
    SessionInput,
    WaitingCall,
    build_messages,
    remaining_calls,
)
from services.session_queue import wait_for_wake
from services.session_settle import settle_turn
from services.session_stream import StreamWriter
from services.session_turn import FormCheck, run_turn_events
from services.workflow import skill_agent
from services.workflow_design import finish_workflow_generation
from services.workflow_execution import WorkflowExecutionService
from services.workflow_execution_access import WorkflowExecutionAccessPolicy

logger = logging.getLogger(__name__)

#: How often the dispatcher looks for due sessions when nothing wakes it.
POLL_INTERVAL_SECONDS = 2.0

#: Most tasks read when describing finished branches; mirrors the scheduler.
_MAX_TASKS = 1000

#: Told to a branch session on every turn, so its agent keeps to its branch.
_BRANCH_CONTEXT = (
    "This is a branch session: it was forked from another session of this "
    "run to work one branch of the workflow's task graph, while other "
    "sessions work the other branches in parallel. Its history up to the "
    "fork is the context it was forked with. Work only the tasks "
    "list_workflow_tasks marks assigned_to_you; tasks assigned to other "
    "sessions are theirs, and may progress while you work. When nothing is "
    "assigned to you any more, reply with a short summary of what this branch "
    "did and its results -- it is handed on to whoever continues from here -- "
    "and stop."
)

#: Told to a consultation session on every turn, so its agent answers
#: questions and leaves the run alone.
_CONSULTATION_CONTEXT = (
    "This is a consultation session. It was forked from a session of this run "
    "that is waiting on someone -- an approver's decision, or the answer to a "
    "form addressed to a person or a team -- so that they and the person who "
    "started the run can ask questions first; each message says who sent it. "
    "Its history up to the fork is that session's context. Answer from that context, from the knowledge bases "
    "linked to the workflow, and from what the run itself records: its tasks, "
    "its approvals, and the files attached to it. MCP server tools cannot be "
    "called here -- no task is in progress in this session -- so do not try; "
    "if a question needs one, say it cannot be answered until the run goes "
    "on. Do not change any task, request an approval or input, schedule a "
    "wait, or write files either -- those tools refuse here too, and the work "
    "continues in the waiting session once the request is settled. When a message is addressed to the "
    "other person rather than to you, acknowledge it in one short sentence. "
    "Nothing said here is passed back to the waiting session."
)

#: Stands in for the input of a ``running`` session whose turn was cut off.
_RECOVERY = SessionInput(kind="recovery")

#: The same, for a design session, whose agent works on task templates.
_DESIGN_RECOVERY = SessionInput(kind="recovery", text=DESIGN_RECOVERY_PROMPT)


class SessionRunner:
    """Runs one server-driven turn at a time for whichever session is due.

    Holds the process-wide collaborators a turn needs; the per-turn ones --
    repositories on a fresh database session, scoped to the session's tenant
    -- are built inside :meth:`run_turn`, since the runner works outside any
    request.
    """

    def __init__(
        self,
        *,
        registry: AgentRegistry,
        skills_store: SkillManager,
        session_service: BaseSessionService,
        app_name: str,
    ) -> None:
        """Store the process-wide collaborators.

        Args:
            registry: Registry resolving each run's ADK agent.
            skills_store: Store locating a skill revision's directory.
            session_service: The ADK session store.
            app_name: Base ADK application name (see :func:`tenant_app_name`).
        """
        self._registry = registry
        self._skills_store = skills_store
        self._session_service = session_service
        self._app_name = app_name

    async def run_turn(self, session_id: str, tenant_id: str) -> None:
        """Run one turn for a due session, if nobody else is running it.

        Args:
            session_id: The ADK session to run.
            tenant_id: The tenant it belongs to.
        """
        async with AsyncSession(database.engine, expire_on_commit=False) as db:
            sessions = SqlExecutionSessionRepository(db, tenant_id=tenant_id)
            row = await sessions.get(session_id)
            if row is None:
                return
            app_name = tenant_app_name(self._app_name, tenant_id)
            try:
                if row.workflow_id is not None:
                    workflow = await SqlWorkflowRepository(
                        db,
                        SqlAgentSkillRepository(db, tenant_id=tenant_id),
                        tenant_id=tenant_id,
                    ).get(row.workflow_id)
                    if workflow is None:
                        return
                    # The ADK session is keyed by the workflow's owner, like
                    # the lock every design run of it takes.
                    key = agent_run_key(app_name, workflow.created_by, session_id)
                    async with advisory_lock(key, wait_seconds=0):
                        await self._run_design_locked(
                            db, tenant_id, session_id, workflow
                        )
                    return
                executions = SqlWorkflowExecutionRepository(db, tenant_id=tenant_id)
                execution = (
                    await executions.get(row.workflow_execution_id)
                    if row.workflow_execution_id
                    else None
                )
                if execution is None:
                    return
                key = agent_run_key(app_name, execution.initiator_id, session_id)
                async with advisory_lock(key, wait_seconds=0):
                    await self._run_locked(db, tenant_id, session_id, execution)
            except LockNotAcquiredError:
                return

    async def _run_locked(
        self,
        db: AsyncSession,
        tenant_id: str,
        session_id: str,
        execution: WorkflowExecution,
    ) -> None:
        """The body of :meth:`run_turn`, once the session's run lock is held."""
        executions = SqlWorkflowExecutionRepository(db, tenant_id=tenant_id)
        sessions = SqlExecutionSessionRepository(db, tenant_id=tenant_id)
        # Re-read under the lock: the row may have moved on since it was due.
        row = await sessions.get(session_id)
        if row is None or row.status not in (
            ExecutionSessionStatus.queued,
            ExecutionSessionStatus.running,
            ExecutionSessionStatus.scheduled,
        ):
            return
        session_input = _input_of(row)
        waiting = [WaitingCall.model_validate(c) for c in row.waiting_on]
        initiator = execution.initiator_id
        await sessions.set_state(
            session_id, status=ExecutionSessionStatus.running, user_id=initiator
        )

        service = self._execution_service(db, tenant_id)
        try:
            agent = await service.agent_for(execution)
        except Exception as exc:
            # A turn cut off after asking someone for input left the request
            # open. No form will come for it now, and it would block the next.
            await SqlInputRequestRepository(db, tenant_id=tenant_id).cancel_pending(
                session_id, user_id=initiator
            )
            await _fail_unresolved(db, sessions, session_id, exc, user_id=initiator)
            return
        app_name = tenant_app_name(self._app_name, tenant_id)
        parent_id = row.parent_id
        fork_event_count = row.fork_event_count
        adk_session = await self._session_service.get_session(
            app_name=app_name, user_id=initiator, session_id=session_id
        )
        if parent_id is not None and adk_session is None:
            # A branch's first turn: it starts from its parent's context as it
            # stands now, not as it stood when the branch was planned.
            fork_event_count = await fork_adk_session(
                self._session_service,
                app_name=app_name,
                user_id=initiator,
                parent_id=parent_id,
                child_id=session_id,
            )
            await sessions.mark_forked(
                session_id, event_count=fork_event_count, user_id=initiator
            )
            adk_session = await self._session_service.get_session(
                app_name=app_name, user_id=initiator, session_id=session_id
            )
        context = await self._context(db, tenant_id, execution)
        consultation = row.kind is ExecutionSessionKind.consultation
        tools = client_tools()
        if consultation:
            asked = await self._input_request(db, tenant_id, parent_id)
            # Said even when there is none: an earlier turn may have named one.
            context.insert(
                0,
                Context(
                    description=INPUT_REQUEST,
                    value=asked or "The waiting session has no open input request.",
                ),
            )
            context.insert(
                0,
                Context(
                    description="Consultation session", value=_CONSULTATION_CONTEXT
                ),
            )
            tools = [t for t in tools if t.name != RENDER_APPROVAL_TOOL_NAME]
        elif parent_id is not None:
            context.insert(
                0, Context(description="Branch session", value=_BRANCH_CONTEXT)
            )
        else:
            reports = await self._branch_reports(
                db, tenant_id, executions, execution.id
            )
            if reports:
                context.insert(0, Context(description=BRANCH_REPORTS, value=reports))
        run_id = str(uuid.uuid4())
        turn_started = datetime.now(UTC)
        input_data = with_user_id(
            RunAgentInput(
                thread_id=session_id,
                run_id=run_id,
                state={},
                messages=build_messages(waiting, session_input),
                tools=tools,
                context=context,
                forwarded_props={},
            ),
            initiator,
            # A person's own input runs with their authority -- an approver
            # asking in a consultation must not gain the initiator's -- and so does
            # the recovery of a turn they started. Input nobody typed (kickoff,
            # a decision's resumption) runs as the initiator.
            acting_user_id=session_input.acting_user_id or initiator,
        )
        cut_off = _cut_off_turn(row)
        if cut_off is not None:
            start, sender = cut_off
            await service.record_new_senders(
                execution.id,
                await service.attributable_keys(execution.id, session_id, upto=start),
                sender,
                session_id=session_id,
            )
        prior_keys = await service.attributable_keys(execution.id, session_id)
        events: list[BaseEvent] = []
        try:
            await _stream_turn(
                db,
                sessions,
                agent,
                input_data,
                events,
                event_index=len(adk_session.events) if adk_session else 0,
                user_id=initiator,
                check_form=lambda arguments: check_collection_form(
                    arguments, tenant_id=tenant_id, session_id=session_id
                ),
            )
        finally:
            with anyio.CancelScope(shield=True):
                if session_input.sender_id is not None:
                    await service.record_new_senders(
                        execution.id,
                        prior_keys,
                        session_input.sender_id,
                        session_id=session_id,
                    )
                # A branch's copied events belong to its parent's tasks; only
                # its own are associated here.
                await service.record_message_tasks(
                    execution.id, session_id=session_id, start=fork_event_count
                )
                # The turn's tools wrote tasks and the run's outcome through
                # sessions of their own; what this one cached is stale.
                execution_id = execution.id
                db.expire_all()
                await settle_turn(
                    sessions=sessions,
                    approvals=self._approvals(db, tenant_id, executions),
                    executions=executions,
                    tasks=_task_repo(db, tenant_id, executions),
                    input_requests=SqlInputRequestRepository(db, tenant_id=tenant_id),
                    session_id=session_id,
                    turn_started=turn_started,
                    input_kind=session_input.kind,
                    execution_id=execution_id,
                    waiting=remaining_calls(waiting, session_input, events),
                    events=events,
                    failed=_turn_failed(events),
                    user_id=initiator,
                )

    async def _run_design_locked(
        self,
        db: AsyncSession,
        tenant_id: str,
        session_id: str,
        workflow: Workflow,
    ) -> None:
        """Run a turn of a workflow's design session, once its run lock is held.

        The ``generation`` input runs the unattended ``initial_design`` agent
        with no client tools, as "Generate workflow" always has, and hands the
        outcome to :func:`services.workflow_design.finish_workflow_generation`;
        any other input runs the interactive ``design`` agent, which may draw
        a form (``render_a2ui``) and then waits for its answer. Either acts
        with the authority of whoever sent the input.
        """
        sessions = SqlExecutionSessionRepository(db, tenant_id=tenant_id)
        # Re-read under the lock: the row may have moved on since it was due.
        row = await sessions.get(session_id)
        if row is None or row.status not in (
            ExecutionSessionStatus.queued,
            ExecutionSessionStatus.running,
        ):
            return
        owner = workflow.created_by
        if (
            row.status is ExecutionSessionStatus.running
            and row.pending_input is None
            and workflow.status is WorkflowStatus.generating
        ):
            # The generation turn ended -- its input is cleared once it does --
            # but the process died before recording how. Running the agent
            # again would not finish the workflow; failing it does, leaving the
            # templates and the conversation to carry on from.
            await finish_workflow_generation(
                workflow.id,
                user_id=owner,
                session_service=self._session_service,
                app_name=self._app_name,
                crash=RuntimeError("the design run ended before it finished"),
            )
            await sessions.set_state(
                session_id,
                status=ExecutionSessionStatus.idle,
                user_id=owner,
                clear_input=True,
            )
            return
        session_input = _input_of(row)
        waiting = [WaitingCall.model_validate(c) for c in row.waiting_on]
        acting = session_input.acting_user_id or owner
        generation = session_input.kind == "generation"
        await sessions.set_state(
            session_id, status=ExecutionSessionStatus.running, user_id=owner
        )

        async def finish(
            run_error: RunErrorEvent | None = None, crash: Exception | None = None
        ) -> None:
            """Finish a generation run, whatever became of it."""
            if generation:
                await finish_workflow_generation(
                    workflow.id,
                    user_id=acting,
                    session_service=self._session_service,
                    app_name=self._app_name,
                    run_error=run_error,
                    crash=crash,
                )

        try:
            agent = await skill_agent(
                workflow.agent_skill_id,
                workflow.agent_skill_commit_sha,
                tenant_id,
                kind=AgentKind.initial_design if generation else AgentKind.design,
                skills=SqlAgentSkillRepository(db, tenant_id=tenant_id),
                skills_store=self._skills_store,
                registry=self._registry,
                llms=LlmSettingsResolver(db, get_secret_cipher()),
            )
        except Exception as exc:
            # Finished first, while the row is still ``running``: a process
            # that dies in between leaves it due, not the workflow generating.
            await finish(crash=exc)
            await _fail_unresolved(db, sessions, session_id, exc, user_id=owner)
            return
        app_name = tenant_app_name(self._app_name, tenant_id)
        adk_session = await self._session_service.get_session(
            app_name=app_name, user_id=owner, session_id=session_id
        )
        run_id = str(uuid.uuid4())
        input_data = with_user_id(
            RunAgentInput(
                thread_id=session_id,
                run_id=run_id,
                state={},
                messages=build_messages(waiting, session_input),
                # The generation run is unattended: nobody is there to answer
                # a form. The design agent asks for no approvals either.
                tools=[]
                if generation
                else [t for t in client_tools() if t.name != RENDER_APPROVAL_TOOL_NAME],
                context=[] if generation else a2ui_context(),
                forwarded_props={},
            ),
            owner,
            acting_user_id=acting,
        )
        meta = SqlMessageMetaRepository(db, tenant_id=tenant_id)
        scope = MessageScope.design_session(workflow.id)
        cut_off = _cut_off_turn(row)
        if cut_off is not None:
            start, sender = cut_off
            await session_attribution.record_new_senders(
                meta,
                scope,
                adk_session,
                session_attribution.attributable_keys(adk_session, start),
                sender,
            )
        prior_keys = session_attribution.attributable_keys(adk_session)
        events: list[BaseEvent] = []
        try:
            await _stream_turn(
                db,
                sessions,
                agent,
                input_data,
                events,
                event_index=len(adk_session.events) if adk_session else 0,
                user_id=owner,
            )
        finally:
            with anyio.CancelScope(shield=True):
                if session_input.sender_id is not None:
                    await session_attribution.record_new_senders(
                        meta,
                        scope,
                        await self._session_service.get_session(
                            app_name=app_name, user_id=owner, session_id=session_id
                        ),
                        prior_keys,
                        session_input.sender_id,
                    )
                run_error = next(
                    (e for e in events if isinstance(e, RunErrorEvent)), None
                )
                still_waiting = remaining_calls(waiting, session_input, events)
                if _turn_failed(events):
                    status = ExecutionSessionStatus.error
                elif any(c.name == RENDER_A2UI_TOOL_NAME for c in still_waiting):
                    status = ExecutionSessionStatus.waiting_for_input
                else:
                    status = ExecutionSessionStatus.idle
                # Finished before the row leaves ``running``: a process that
                # dies in between leaves it due, not the workflow generating.
                if run_error is not None or not _turn_failed(events):
                    await finish(run_error=run_error)
                else:
                    await finish(
                        crash=RuntimeError("the design run ended before it finished")
                    )
                await sessions.set_state(
                    session_id,
                    status=status,
                    user_id=owner,
                    waiting_on=[c.model_dump() for c in still_waiting],
                    clear_input=True,
                )

    async def _context(
        self, db: AsyncSession, tenant_id: str, execution: WorkflowExecution
    ) -> list[Context]:
        """Build the turn's context the way the agent route does for a browser turn."""
        settings = get_settings()
        files = await build_session_file_store(
            db,
            tenant_id=tenant_id,
            max_file_bytes=settings.session_file_max_bytes,
            max_total_bytes=settings.session_files_max_total_bytes,
        ).list(execution.id)
        context = [Context(description=CURRENT_TIME, value=current_time())]
        if execution.prompt:
            context.append(
                Context(description="Workflow prompt", value=execution.prompt)
            )
        if files:
            context.append(
                Context(
                    description=SESSION_FILES,
                    value=describe_session_files(files),
                )
            )
        return context + a2ui_context()

    async def _input_request(
        self, db: AsyncSession, tenant_id: str, waiting_session_id: str | None
    ) -> str:
        """Describe the request for input a consultation was opened about.

        The copied history may stop before it: an agent that asks and draws the
        form in one response leaves a single event whose form call is still
        open, and a fork stops before such an event
        (:func:`infrastructure.session_fork.balanced_prefix`). An approval needs
        no such help -- showing its controls takes the id its request returned,
        so the request is always an earlier event.

        Args:
            db: The turn's database session.
            tenant_id: The tenant the run belongs to.
            waiting_session_id: The session the consultation was forked from.

        Returns:
            What was asked, and of whom, or an empty string when that session
            is not waiting for anyone's input.
        """
        if waiting_session_id is None:
            return ""
        request = await SqlInputRequestRepository(
            db, tenant_id=tenant_id
        ).pending_for_session(waiting_session_id)
        if request is None:
            return ""
        users = SqlUserRepository(db)
        if request.assignee:
            user = await users.get(request.assignee)
            name = f"{user.first_name} {user.last_name}" if user else request.assignee
        else:
            group_id = request.assignee_group_id or ""
            group = await SqlUserGroupRepository(db, users, tenant_id=tenant_id).get(
                group_id
            )
            name = f"the group {group.name if group else group_id}"
        lines = [
            "The waiting session asked for input with a form. The history above "
            "may not show it.",
            f"Asked of: {name}",
            f"Title: {request.title}",
        ]
        if request.description:
            lines.append(f"Description: {request.description}")
        return "\n".join(lines)

    async def _branch_reports(
        self,
        db: AsyncSession,
        tenant_id: str,
        executions: SqlWorkflowExecutionRepository,
        execution_id: str,
    ) -> str:
        """Describe what each finished branch session of a run did, for the main session.

        A join is picked up by the main session, which did not see the branches
        feeding it being worked; their summaries are how it learns the results.
        Carried as context on every main-session turn rather than in the note
        that assigns the join, so they arrive even when the main session was
        busy at that moment.

        Returns:
            One line per finished branch -- the tasks it worked and its
            summary -- or an empty string when no branch has finished.
        """
        sessions = SqlExecutionSessionRepository(db, tenant_id=tenant_id)
        branches = [
            s
            for s in await sessions.list_for_execution(execution_id)
            if s.parent_id is not None
            and s.kind is ExecutionSessionKind.task
            and s.summary
        ]
        if not branches:
            return ""
        tasks = await _task_repo(db, tenant_id, executions).list(
            limit=_MAX_TASKS, offset=0, workflow_execution_id=execution_id
        )
        lines = []
        for branch in branches:
            titles = ", ".join(t.title for t in tasks if t.session_id == branch.id)
            lines.append(f"- {titles or 'a branch'}: {branch.summary}")
        return (
            "Branches of this run were worked in parallel in other sessions. "
            "What each reported when it finished:\n" + "\n".join(lines)
        )

    def _approvals(
        self,
        db: AsyncSession,
        tenant_id: str,
        executions: SqlWorkflowExecutionRepository,
    ) -> SqlApprovalRepository:
        """Build an unrestricted approval repository on the turn's database session."""
        groups = SqlUserGroupRepository(db, SqlUserRepository(db), tenant_id=tenant_id)
        return SqlApprovalRepository(db, executions, groups, tenant_id=tenant_id)

    def _execution_service(
        self, db: AsyncSession, tenant_id: str
    ) -> WorkflowExecutionService:
        """Build the execution service on the turn's database session.

        Unrestricted by access-control tags, like every background job: the
        runner acts for the run itself. Its access policy is never consulted --
        the runner only resolves the agent and records attribution.
        """
        executions = SqlWorkflowExecutionRepository(db, tenant_id=tenant_id)
        groups = SqlUserGroupRepository(db, SqlUserRepository(db), tenant_id=tenant_id)
        approvals = SqlApprovalRepository(db, executions, groups, tenant_id=tenant_id)
        return WorkflowExecutionService(
            executions,
            _task_repo(db, tenant_id, executions),
            SqlMessageMetaRepository(db, tenant_id=tenant_id),
            SqlMcpToolInvocationRepository(db, tenant_id=tenant_id),
            SqlAgentSkillRepository(db, tenant_id=tenant_id),
            self._skills_store,
            self._registry,
            LlmSettingsResolver(db, get_secret_cipher()),
            self._session_service,
            self._app_name,
            WorkflowExecutionAccessPolicy(
                approvals,
                ApproverGroupResolver(groups, SqlEffectiveRoleRepository(db)),
                SqlInputRequestRepository(db, tenant_id=tenant_id),
            ),
            SqlInputRequestRepository(db, tenant_id=tenant_id),
            SqlExecutionSessionRepository(db, tenant_id=tenant_id),
            SessionStreamRepository(db),
            _collector(db, tenant_id, executions),
        )


def _task_repo(
    db: AsyncSession, tenant_id: str, executions: SqlWorkflowExecutionRepository
) -> SqlWorkflowTaskRepository:
    """Build the task repository on a turn's database session."""
    return SqlWorkflowTaskRepository(
        db,
        executions,
        SqlMCPServerRepository(db, tenant_id=tenant_id),
        tenant_id=tenant_id,
    )


def _collector(
    db: AsyncSession, tenant_id: str, executions: SqlWorkflowExecutionRepository
) -> DataCollector:
    """Build the collector of the tasks' data on a turn's database session."""
    return DataCollector(
        SqlDataRecordRepository(db, tenant_id=tenant_id),
        SqlDataSchemaRepository(db, tenant_id=tenant_id),
        _task_repo(db, tenant_id, executions),
    )


async def check_collection_form(
    arguments: str, *, tenant_id: str, session_id: str
) -> str | None:
    """Check a form drawn in a run's session, if it collects a task's data.

    Uses a database session of its own: the turn's tools have just written the
    task's status through theirs.

    Args:
        arguments: The ``render_a2ui`` call's arguments.
        tenant_id: The tenant the run belongs to.
        session_id: The session that drew the form.

    Returns:
        What the agent has to change, or ``None``.
    """
    task_id = collection_task_id(arguments)
    if task_id is None:
        return None
    async with AsyncSession(database.engine) as db:
        executions = SqlWorkflowExecutionRepository(db, tenant_id=tenant_id)
        return await _collector(db, tenant_id, executions).form_error(
            arguments, task_id, session_id
        )


def current_time() -> str:
    """Describe the current time for the agent, in UTC and the deployment's zone.

    The agent needs it to turn a task's time requirement ("not before 9:00
    tomorrow") into the absolute time it passes to ``wait_until``. The
    deployment's zone is ``TIMEZONE``, which ``wait_until`` also reads
    a time without an offset in.
    """
    now = datetime.now(UTC)
    zone = get_settings().timezone
    local = now.astimezone(ZoneInfo(zone))
    return (
        f"{now.isoformat(timespec='seconds')} (UTC); "
        f"{local.isoformat(timespec='seconds')} ({zone}, the local time zone)"
    )


async def _fail_unresolved(
    db: AsyncSession,
    sessions: SqlExecutionSessionRepository,
    session_id: str,
    exc: Exception,
    *,
    user_id: str,
) -> None:
    """Leave a session whose agent could not be resolved in ``error``.

    Left ``running``, it would be retried on every poll. Call from the
    ``except`` block, so the traceback is logged.
    """
    logger.exception("cannot resolve the agent for session %s", session_id)
    if isinstance(exc, LlmNotConfiguredError):
        # The one cause its viewers can act on: tell them, as a turn that
        # ended in an error.
        writer = StreamWriter(db, session_id, str(uuid.uuid4()))
        await writer.start()
        await writer.write(RunErrorEvent(message=str(exc), code=exc.code))
        await writer.flush()
    await sessions.set_state(
        session_id,
        status=ExecutionSessionStatus.error,
        user_id=user_id,
        clear_input=True,
    )


async def _stream_turn(
    db: AsyncSession,
    sessions: SqlExecutionSessionRepository,
    agent: ADKAgent,
    input_data: RunAgentInput,
    events: list[BaseEvent],
    *,
    event_index: int,
    user_id: str,
    check_form: FormCheck | None = None,
) -> None:
    """Run a turn's agent, streaming its events to the session's viewers.

    A form the browser could not draw is written again within the turn
    (:func:`services.session_turn.run_turn_events`).

    Marks the session's row with the turn's run while it streams, and clears
    the run and the input once it ends, however it ends. ``events`` collects
    what the turn produced; it is the caller's, so a turn cut off still leaves
    the caller what it streamed.

    Args:
        db: The turn's database session.
        sessions: Repository holding the session's row.
        agent: The agent to run.
        input_data: The turn's input; its ``thread_id`` is the session.
        events: Receives each event the turn produced, in order.
        event_index: Where the turn's events start in the ADK session.
        user_id: Recorded on the row's audit fields.
        check_form: A further check a drawable form has to pass.
    """
    session_id = input_data.thread_id
    run_id = input_data.run_id
    await sessions.mark_run(
        session_id, run_id=run_id, event_index=event_index, user_id=user_id
    )
    writer = StreamWriter(db, session_id, run_id)
    await writer.start()
    try:
        async with aclosing(run_turn_events(agent, input_data, check_form)) as stream:
            async for event in stream:
                events.append(event)
                await writer.write(event)
    finally:
        with anyio.CancelScope(shield=True):
            await writer.flush()
            # Clearing the input with the run id keeps a history read in
            # between from showing the turn's message twice: once from the
            # history, once as still pending.
            await sessions.mark_run(
                session_id,
                run_id=None,
                event_index=0,
                user_id=user_id,
                clear_input=True,
            )


def _turn_failed(events: Sequence[BaseEvent]) -> bool:
    """Whether a turn ended in an error, or was cut off before it finished."""
    return any(isinstance(e, RunErrorEvent) for e in events) or not any(
        e.type == EventType.RUN_FINISHED for e in events
    )


def _cut_off_turn(row: ExecutionSession) -> tuple[int, str] | None:
    """Return where a cut-off turn's events start, and who sent its input.

    A turn records its sender's messages once it ends, so one whose process
    died recorded none. Its recovery runs on the recovery prompt, which nobody
    sent; what the cut-off turn did append -- its message, a form's answer --
    is attributed with this before the recovery starts.

    Returns:
        The ADK event index the cut-off turn started at and its input's sender,
        or ``None`` unless the row is a ``running`` turn that was cut off
        mid-run with a sender.
    """
    pending = row.pending_input
    if (
        row.status is not ExecutionSessionStatus.running
        or row.active_run_id is None
        or not pending
        or not pending.get("sender_id")
    ):
        return None
    return row.run_event_index, str(pending["sender_id"])


def _input_of(row: ExecutionSession) -> SessionInput:
    """Return the input a due session's turn runs on.

    A ``running`` row is only due when the process running it died -- a live
    turn holds the lock -- so it is resumed with the recovery prompt in place
    of any text it was given, still on behalf of whoever sent it. A
    ``scheduled`` row is due because its ``resume_at``
    has come, and is told so.
    """
    if row.status is ExecutionSessionStatus.scheduled:
        # SQLite hands timestamps back naive; they are stored in UTC.
        resume_at = row.resume_at or datetime.now(UTC)
        at = resume_at.replace(tzinfo=resume_at.tzinfo or UTC).isoformat(
            timespec="seconds"
        )
        return SessionInput(
            kind="scheduled",
            text=f"It is now past {at}, the time you chose to wait until with "
            "wait_until. Continue the workflow from where you paused.",
        )
    pending = (
        SessionInput.model_validate(row.pending_input)
        if row.pending_input is not None
        else None
    )
    design = row.kind is ExecutionSessionKind.design
    if pending is None:
        return _DESIGN_RECOVERY if design else _RECOVERY
    if row.status is not ExecutionSessionStatus.running:
        return pending
    # Cut off mid-turn: resumed with the recovery prompt, but still as whoever
    # sent the input -- the session's owner may see more than they do -- and
    # still carrying the answer it gave a form or an approval. A generation run
    # cut off is still a generation run: it has to end in ``draft`` or
    # ``failed``, not stay ``generating``.
    return pending.model_copy(
        update={
            "kind": pending.kind
            if pending.kind in ("tool_result", "generation")
            else "recovery",
            "text": DESIGN_RECOVERY_PROMPT if design else RECOVERY_PROMPT,
            "sender_id": None,
        }
    )


async def run_session_dispatcher(runner: SessionRunner, *, concurrency: int) -> None:
    """Run due sessions' turns until cancelled, at most ``concurrency`` at once.

    Looks for due sessions whenever this process queues input and every
    :data:`POLL_INTERVAL_SECONDS` otherwise -- the poll is what picks up input
    queued on another replica, and sessions whose process died.

    Args:
        runner: The runner that executes each turn.
        concurrency: Most turns this process runs at once.
    """
    slots = asyncio.Semaphore(concurrency)
    in_flight: set[str] = set()
    tasks: set[asyncio.Task[None]] = set()

    async def _one(session_id: str, tenant_id: str) -> None:
        try:
            await runner.run_turn(session_id, tenant_id)
        except Exception:
            logger.exception("session turn failed for session %s", session_id)
        finally:
            in_flight.discard(session_id)
            slots.release()

    try:
        while True:
            try:
                async with AsyncSession(database.engine) as db:
                    due = await due_sessions(db)
            except Exception:
                logger.exception("could not look for due sessions")
                due = []
            for session_id, tenant_id in due:
                if session_id in in_flight:
                    continue
                if slots.locked():
                    break
                await slots.acquire()
                in_flight.add(session_id)
                task = asyncio.create_task(_one(session_id, tenant_id))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            await wait_for_wake(POLL_INTERVAL_SECONDS)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
