"""Use case service for Workflow resources and for their design sessions.

Holds the Workflow read/update/delete operations, the multi-collaborator
``execute`` orchestration (resolve workflow → resolve skill → create a
WorkflowExecution and copy the published task templates into it), and the
workflow's **design session** — the chat its task templates are produced and
refined in. It is identified by its workflow and served here through
:meth:`WorkflowService.get_messages`, :meth:`WorkflowService.send_design_input`
and :meth:`WorkflowService.authorize_design_stream`, mirroring how
``services/workflow_execution.py`` serves an execution's workflow session; its
turns are run by the session runner (:mod:`services.session_runner`), with the
agent :func:`skill_agent` resolves.
Like a workflow session, a design session is shared: every ``developer`` in the
tenant may read and drive it, every ``reviewer`` may also read it, and each
message is attributed to the user who actually sent it. Sharing follows from
the role rather than from a per-record list of participants, so no separate
access policy object is needed — see
:meth:`WorkflowService._assert_design_access`.

Workflows are not created here: they are born from the generation flow in
``services/workflow_design.py``.

Editing a ``published`` workflow moves it to ``modified``: the live task templates have
drifted from the one approved at publish time, so runs keep using the
``WorkflowPublishedVersion`` snapshot until the workflow is published again or
the edits are dropped through :meth:`WorkflowService.discard_changes`.
"""

import builtins
import logging
import secrets
import uuid
from collections.abc import Collection, Sequence

from ag_ui_adk import ADKAgent
from google.adk.sessions import BaseSessionService, Session

from infrastructure.agent import AgentKind, AgentRegistry, tenant_app_name
from infrastructure.llm_settings import LlmSettingsResolver
from infrastructure.skill_manager import SkillManager
from infrastructure.tool_mocks import snapshot_mock
from models.execution_session import (
    ExecutionSession,
    SessionHistory,
    SessionInputCreate,
)
from models.mcp_tool_mock import MCPToolMock
from models.message_meta import MessageScope
from models.user import Role, User, has_any_role
from models.workflow import (
    Workflow,
    WorkflowDesignSource,
    WorkflowRead,
    WorkflowStatus,
    WorkflowUpdate,
)
from models.workflow_execution import WorkflowExecutionCreate, WorkflowExecutionRead
from models.workflow_published_version import (
    WorkflowPublishedVersion,
    WorkflowPublishedVersionTemplate,
    WorkflowVersionRead,
    parse_templates,
    published_workflow_read,
    snapshot_template,
)
from models.workflow_task import WorkflowTaskCreate, WorkflowTaskStatus
from repositories.agent_skill import AgentSkillRepository
from repositories.exceptions import (
    ForbiddenError,
    ForeignKeyViolationError,
    NotFoundError,
    SessionRunInProgressError,
    SkillNotReadyError,
    WorkflowNotDeactivatableError,
    WorkflowNotModifiedError,
    WorkflowNotRunnableError,
)
from repositories.execution_session import ExecutionSessionRepository
from repositories.mcp_tool_mock import MCPToolMockRepository
from repositories.message_meta import MessageMetaRepository
from repositories.query import FilterSpec, SortSpec
from repositories.session_stream import SessionStreamRepository
from repositories.workflow import WorkflowRepository
from repositories.workflow_execution import WorkflowExecutionRepository
from repositories.workflow_published_version import WorkflowPublishedVersionRepository
from repositories.workflow_task import WorkflowTaskRepository
from repositories.workflow_task_template import (
    MAX_TASK_TEMPLATES,
    WorkflowTaskTemplateRepository,
)
from services.execution_branching import assign_runnable_tasks
from services.session_history import read_session_history
from services.session_inputs import (
    EXECUTION_KICKOFF_PROMPT,
    SessionInput,
    WaitingCall,
    input_from_request,
)
from services.session_queue import queue_input

logger = logging.getLogger(__name__)

# Module-level alias for ``list[...]``. ``WorkflowService`` defines a method
# named ``list``, which causes mypy to resolve a bare ``list[...]`` annotation
# in methods declared after it to that method rather than the builtin; the
# alias is evaluated in module scope where ``list`` is unambiguously the
# builtin.
_SnapshotTemplateList = list[WorkflowPublishedVersionTemplate]


def _topo_order(
    templates: Sequence[WorkflowPublishedVersionTemplate],
) -> list[WorkflowPublishedVersionTemplate]:
    """Return the templates ordered so every dependency precedes its dependents.

    Kahn's algorithm seeded in the given input order for stability. A template
    that cannot be placed is left out, never placed with a dependency missing:
    one on a cycle, one depending on a template that is not in ``templates``,
    and everything downstream of either. The repository refuses an edge that
    closes a cycle, but checks before it writes, so concurrent edits can still
    leave one behind.

    Args:
        templates: The workflow's task templates.

    Returns:
        The templates in dependency order, fewer than given when some cannot be
        placed.
    """
    by_id = {t.id: t for t in templates}
    indegree = {t.id: len(t.depends_on_ids) for t in templates}
    dependents: dict[str, list[str]] = {t.id: [] for t in templates}
    for template in templates:
        for dep_id in template.depends_on_ids:
            if dep_id in by_id:
                dependents[dep_id].append(template.id)
    queue = [t.id for t in templates if indegree[t.id] == 0]
    order: list[str] = []
    while queue:
        node = queue.pop(0)
        order.append(node)
        for child in dependents[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    return [by_id[tid] for tid in order]


#: Alias for ``list[WorkflowRead]``: the ``list`` method below shadows the
#: builtin inside the service class body.
_ReadList = list[WorkflowRead]


async def build_workflow_read(
    workflows: WorkflowRepository, workflow: Workflow
) -> WorkflowRead:
    """Project one Workflow into its API read view, attaching its tags.

    A module-level function rather than a method because two services return
    workflows to the API — this one and
    :class:`services.workflow_design.WorkflowDesignService`, which owns publish,
    deactivate, and the description regeneration — and both need the identical
    projection.

    Args:
        workflows: Repository used to read the workflow's tag attachments.
        workflow: The persisted workflow to project.

    Returns:
        The read view, with tag ids attached.
    """
    return WorkflowRead.from_workflow(
        workflow, tag_ids=await workflows.tag_ids_for(workflow.id)
    )


def prompt_hidden_from(caller_roles: Collection[str]) -> bool:
    """Return whether this caller may not read workflow prompts.

    A workflow's ``prompt`` and ``generated_prompt`` -- and the ``prompt`` a
    run copied from them -- are what its runs are told to do, so they are
    shown only to the roles that design, review, or administer workflows.
    Everyone else is served ``None`` in their place, and the list queries
    treat the columns as ``NULL`` for them so a filter cannot read them back
    either. A workflow's ``internal_notes`` follow the same rule: they are
    written for exactly these roles.

    Args:
        caller_roles: The caller's effective roles.

    Returns:
        ``True`` unless the caller is an ``admin``, ``developer``, or
        ``reviewer`` (or, via the bypass, a ``super_admin``).
    """
    return not has_any_role(caller_roles, Role.admin, Role.developer, Role.reviewer)


def _without_hidden_prompt(
    read: WorkflowRead, caller_roles: Collection[str]
) -> WorkflowRead:
    """Blank a read view's prompts and notes when the caller may not read them.

    Args:
        read: The read view about to be returned.
        caller_roles: The caller's effective roles.

    Returns:
        ``read`` itself, or a copy without ``prompt``, ``generated_prompt``,
        and ``internal_notes``.
    """
    if not prompt_hidden_from(caller_roles):
        return read
    return read.model_copy(
        update={"prompt": None, "generated_prompt": None, "internal_notes": None}
    )


def draft_hidden_from(workflow: Workflow, caller_roles: Collection[str]) -> bool:
    """Return whether ``workflow`` is a draft this caller may not see.

    The one statement of the draft-visibility rule -- see
    :meth:`WorkflowService.get_for_read` -- shared with
    :class:`services.workflow_task_template.WorkflowTaskTemplateService`, so a
    draft's templates are hidden from exactly the callers its workflow is.

    Args:
        workflow: The workflow to judge.
        caller_roles: The caller's effective roles.

    Returns:
        ``True`` when the workflow is ``draft`` and the caller is neither a
        ``developer`` nor a ``reviewer`` (nor, via the bypass, a
        ``super_admin``).
    """
    return workflow.status == WorkflowStatus.draft and not has_any_role(
        caller_roles, Role.developer, Role.reviewer
    )


class WorkflowService:
    """Application service orchestrating Workflow and design-session operations."""

    def __init__(
        self,
        workflows: WorkflowRepository,
        skills: AgentSkillRepository,
        execution_repo: WorkflowExecutionRepository,
        templates: WorkflowTaskTemplateRepository,
        tasks: WorkflowTaskRepository,
        sessions: ExecutionSessionRepository,
        versions: WorkflowPublishedVersionRepository,
        meta: MessageMetaRepository,
        mocks: MCPToolMockRepository,
        stream: SessionStreamRepository,
        llms: LlmSettingsResolver,
        session_service: BaseSessionService,
        app_name: str,
    ) -> None:
        """Initialize the service.

        Args:
            workflows: Repository providing Workflow persistence.
            skills: Repository providing AgentSkill persistence.
            execution_repo: Repository providing WorkflowExecution persistence.
            templates: Repository providing WorkflowTaskTemplate persistence,
                read at execute time to copy the task templates into the new session.
            tasks: Repository providing WorkflowTask persistence, written at
                execute time with the copied tasks.
            sessions: Repository holding a run's ADK sessions, written at
                execute time with the main session and its first assignments.
            versions: Repository holding the snapshot taken at publish time,
                which a ``modified`` workflow runs against and
                :meth:`discard_changes` restores from.
            meta: Repository recording and reading per-message sender
                attribution for the shared design session.
            mocks: Repository providing MCPToolMock persistence, read at execute
                time to snapshot the mocks a draft run applies.
            stream: Repository holding the design session's streamed events,
                read for the cursor its history hands a viewer.
            llms: Resolver of the LLM the workflow's tenant runs its agents on.
            session_service: ADK session store holding the design chat history.
            app_name: ADK application name keying sessions in the store.
        """
        self._workflows = workflows
        self._skills = skills
        self._execution_repo = execution_repo
        self._templates = templates
        self._tasks = tasks
        self._sessions = sessions
        self._versions = versions
        self._meta = meta
        self._mocks = mocks
        self._stream = stream
        self._llms = llms
        self._session_service = session_service
        self._app_name = app_name

    async def get(self, workflow_id: str) -> Workflow:
        """Return the Workflow with the given ID.

        Args:
            workflow_id: Identifier of the workflow to fetch.

        Returns:
            The matching Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
        """
        workflow = await self._workflows.get(workflow_id)
        if workflow is None:
            raise NotFoundError("Workflow", workflow_id)
        return workflow

    async def get_for_read(
        self, workflow_id: str, *, caller_roles: Collection[str]
    ) -> Workflow:
        """Return the Workflow with the given ID, authorizing draft visibility.

        A ``draft`` workflow can only be created or edited by a ``developer``
        (or, via the ``super_admin`` bypass, a ``super_admin``), and only a
        ``developer`` may execute it pre-publish -- see :meth:`execute`. A
        ``reviewer`` cannot edit or execute it, but shares the same *view* of
        it, since reviewing a draft is the point of the role. This extends
        that same visibility rule: any other caller (``requester``,
        ``approver``, plain ``admin``) gets a 404 rather than a 403, so a
        draft's existence is never confirmed to someone who couldn't act on
        it, matching ``services.user._assert_tenant_visible``'s convention.

        Args:
            workflow_id: Identifier of the workflow to fetch.
            caller_roles: The caller's effective roles, including any
                inherited from their groups.

        Returns:
            The matching Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID, or it is
                ``draft`` and the caller is not a developer, reviewer, or
                super admin.
        """
        workflow = await self.get(workflow_id)
        if draft_hidden_from(workflow, caller_roles):
            raise NotFoundError("Workflow", workflow_id)
        return workflow

    @staticmethod
    def _assert_design_access(
        workflow: Workflow,
        caller: User,
        caller_roles: Collection[str],
        *,
        write: bool = True,
    ) -> None:
        """Reject callers with no business in this workflow's design session.

        Driving the chat (``write=True``, the default) is developer work — the
        same role that gates editing and publishing a workflow — so every
        ``developer`` in the tenant may drive it. Reading it (``write=False``) is
        also open to ``reviewer``, since the design conversation is part of
        what a reviewer needs to see before deciding whether to publish.
        ``has_any_role`` lets a ``super_admin`` through either way. The
        workflow's ``created_by`` is admitted explicitly as well, so the user
        who generated it is not locked out of their own conversation if their
        ``developer`` role is later revoked.

        The tenant boundary, when there is one, is enforced a layer below --
        by whichever repository fetched the workflow, not by this method.
        ``get_for_design`` reaches this after fetching through the ordinary,
        tenant-scoped repository for every caller except one: a platform-scoped
        super_admin who has selected "All tenants" reaches ``get_messages``
        and ``authorize_design_stream`` with no tenant filter (``GET`` only --
        ``POST /workflows/{id}/input``'s ``send_design_input`` is refused the
        all-tenants scope, as every write is). In that read-only, all-tenants mode
        ``tenant_id`` is unfiltered, so another tenant's workflow resolves
        instead of 404ing, and the checks below are the *only* thing standing
        between an unrelated caller and another tenant's design session --
        there is no tenant boundary left to fall back on.

        Args:
            workflow: The workflow whose design session is being operated on.
            caller: The authenticated user performing the operation.
            caller_roles: The caller's effective roles — direct grants plus
                everything inherited from their groups — so a ``developer``
                held only through a group still admits them.
            write: Whether this is a write (driving the chat) rather than a
                read (fetching its history). Only a read admits ``reviewer``.

        Raises:
            ForbiddenError: If the caller is neither an admitted role nor the
                workflow's creator.
        """
        if caller.id == workflow.created_by:
            return
        allowed = (Role.developer,) if write else (Role.developer, Role.reviewer)
        if has_any_role(caller_roles, *allowed):
            return
        raise ForbiddenError("Only developers can access this design session")

    async def get_for_design(
        self,
        workflow_id: str,
        *,
        caller: User,
        caller_roles: Collection[str],
        write: bool = True,
    ) -> Workflow:
        """Return a Workflow, authorizing the caller against its design session.

        Args:
            workflow_id: Identifier of the workflow to fetch.
            caller: The authenticated user requesting the design session.
            caller_roles: The caller's effective roles, including any inherited
                from their groups.
            write: Whether this is a write (driving the chat) rather than a
                read (fetching its history) — see :meth:`_assert_design_access`.

        Returns:
            The matching Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForbiddenError: If the caller is neither an admitted role nor the
                workflow's creator.
        """
        workflow = await self.get(workflow_id)
        self._assert_design_access(workflow, caller, caller_roles, write=write)
        return workflow

    async def _adk_session(self, workflow: Workflow) -> Session | None:
        """Return the ADK session holding a workflow's design session chat.

        Keyed by the workflow's ``created_by``, not the current user, so every
        developer in the tenant reads and writes the one shared conversation
        rather than forking a private session of their own.

        Args:
            workflow: The workflow whose design chat to look up.

        Returns:
            The ADK session, or ``None`` when it does not exist yet (the
            background generation run has not started).
        """
        return await self._session_service.get_session(
            app_name=tenant_app_name(self._app_name, workflow.tenant_id),
            user_id=workflow.created_by,
            session_id=workflow.session_id,
        )

    async def get_messages(
        self,
        workflow_id: str,
        *,
        caller: User,
        caller_roles: Collection[str],
    ) -> SessionHistory:
        """Return the design session's chat history and the cursor to stream it from.

        The history is keyed by the session's owner (``created_by``), so every
        developer sees the one shared conversation. Each message carries the
        ``senderUserId`` recorded for it, letting the UI show who said what;
        agent messages and the generation run's messages have none and fall
        back in the UI. ``workflowTaskId`` is always ``None`` here -- a design
        session edits task *templates*, not the status-ful tasks a run works
        through -- but is still emitted so the payload shape matches the
        workflow-execution messages endpoint and the frontend chat components
        can be reused unchanged. A turn under way is left to the stream, and
        its message shown as pending -- see
        :func:`services.session_history.read_session_history`.

        Args:
            workflow_id: Identifier of the workflow whose messages to fetch.
            caller: The authenticated user requesting the history.
            caller_roles: The caller's effective roles, including any inherited
                from their groups.

        Returns:
            The messages, as plain JSON-serializable dicts, and the stream
            cursor. Empty, at cursor ``0``, when the ADK session does not exist
            yet.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForbiddenError: If the caller is none of developer, reviewer,
                super admin, or the workflow's creator.
        """
        workflow = await self.get_for_design(
            workflow_id, caller=caller, caller_roles=caller_roles, write=False
        )
        return await read_session_history(
            session_id=workflow.session_id,
            row=await self._sessions.get(workflow.session_id),
            stream=self._stream,
            meta=self._meta,
            scope=MessageScope.design_session(workflow_id),
            load_session=lambda: self._adk_session(workflow),
        )

    async def authorize_design_stream(
        self, workflow_id: str, *, caller: User, caller_roles: Collection[str]
    ) -> str:
        """Check the caller may watch the design session's stream, before it is opened.

        Read access, like the history: a reviewer may watch the design being
        written without being able to drive it.

        Returns:
            The design session's id, to stream.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForbiddenError: If the caller is none of developer, reviewer,
                super admin, or the workflow's creator.
        """
        workflow = await self.get_for_design(
            workflow_id, caller=caller, caller_roles=caller_roles, write=False
        )
        return workflow.session_id

    async def send_design_input(
        self,
        workflow_id: str,
        data: SessionInputCreate,
        *,
        caller: User,
        caller_roles: Collection[str],
    ) -> ExecutionSession:
        """Queue a person's input for the design session's next turn, which the server runs.

        Driving the chat is developer work (see :meth:`_assert_design_access`).
        The turn runs with the sender's own authority, so the design agent's
        tools see only what the sender may see, and its messages are
        attributed to them in the shared chat.

        Args:
            workflow_id: Identifier of the workflow whose design session to drive.
            data: A chat message, or the answer to a form the session waits on.
            caller: The authenticated user sending it.
            caller_roles: The caller's effective roles.

        Returns:
            The design session, now ``queued``.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForbiddenError: If the caller may not drive the design session.
            SessionInputValidationError: If the input is empty, or answers a
                form the session is not waiting on.
            SessionRunInProgressError: If the session already has a turn queued
                or running -- the generation run included.
            LlmNotConfiguredError: If the tenant has no LLM to run the turn on.
        """
        workflow = await self.get_for_design(
            workflow_id, caller=caller, caller_roles=caller_roles
        )
        # Read before anything commits: a commit on the request's database
        # session expires the loaded workflow.
        session_id = workflow.session_id
        caller_id = caller.id
        await self._llms.ensure_configured(workflow.tenant_id)
        row = await self._sessions.ensure_design(
            workflow_id=workflow_id, session_id=session_id, user_id=caller_id
        )
        session_input = input_from_request(
            data, [WaitingCall.model_validate(c) for c in row.waiting_on], caller_id
        )
        if not await queue_input(
            self._sessions, session_id, session_input, user_id=caller_id
        ):
            raise SessionRunInProgressError(session_id)
        queued = await self._sessions.get(session_id)
        if queued is None:  # pragma: no cover - ensured above
            raise NotFoundError("DesignSession", session_id)
        return queued

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        caller_roles: Collection[str],
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        tag_ids: Sequence[str] = (),
    ) -> list[Workflow]:
        """Return a page of Workflow records visible to the caller.

        A caller who is not a ``developer`` (or, via the ``super_admin``
        bypass, a ``super_admin``) never sees ``draft`` workflows: a matching
        ``status:ne:draft`` filter is appended to ``filters``, combining with
        (never widening) whatever the caller supplied -- mirrors
        ``UserService.list``'s tenant-scoping filter
        (``services/user.py``). A ``reviewer`` is treated the same as a
        ``developer`` here, since reviewing a draft is the point of the role.

        The same caller is also served the published view (see
        :meth:`to_read`), so the query is asked to filter and sort on the
        snapshot's values rather than the live row's. Without that a client
        could search the name of a ``modified`` workflow it is not allowed to
        read, and would get a page whose contents did not match what it typed.

        Args:
            limit: Maximum number of records to return.
            offset: Number of records to skip.
            caller_roles: The caller's effective roles, including any
                inherited from their groups.
            sort: Ordering instructions applied to the query.
            filters: Field filters applied to the query.
            tag_ids: Narrows the page to workflows carrying every listed tag.

        Returns:
            The requested page of workflows.
        """
        if not has_any_role(caller_roles, Role.developer, Role.reviewer):
            filters = (
                *filters,
                FilterSpec(field="status", op="ne", value=WorkflowStatus.draft.value),
            )
        return await self._workflows.list(
            limit=limit,
            offset=offset,
            sort=sort,
            filters=filters,
            tag_ids=tag_ids,
            published_view=self._published_view(caller_roles),
            hide_prompt=prompt_hidden_from(caller_roles),
        )

    @staticmethod
    def _published_view(caller_roles: Collection[str]) -> bool:
        """Return whether this caller reads workflows through the published view.

        Args:
            caller_roles: The caller's effective roles.

        Returns:
            ``True`` for everyone but a ``developer`` or ``reviewer`` (and,
            via the ``super_admin`` bypass, a ``super_admin``).
        """
        return not has_any_role(caller_roles, Role.developer, Role.reviewer)

    async def _versions_for(
        self, workflows: Sequence[Workflow], *, caller_roles: Collection[str]
    ) -> dict[str, WorkflowPublishedVersion]:
        """Read the snapshots needed to project these workflows for this caller.

        Args:
            workflows: The records about to be projected.
            caller_roles: The caller's effective roles.

        Returns:
            The snapshots of the ``modified`` workflows among ``workflows``,
            keyed by workflow id -- empty when the caller reads the live rows.
        """
        if not self._published_view(caller_roles):
            return {}
        ids = [x.id for x in workflows if x.status is WorkflowStatus.modified]
        return await self._versions.get_many(ids)

    async def to_read(
        self, workflow: Workflow, *, caller_roles: Collection[str]
    ) -> WorkflowRead:
        """Project one Workflow into its API read view, attaching its tags.

        A caller who is not a ``developer`` gets the **published view**: a
        ``modified`` workflow is reported with the name, description, prompt,
        and status recorded at publish time, so unpublished edits never leave
        the design session. See
        :func:`~models.workflow_published_version.published_workflow_read`.
        A caller who may not read prompts at all (:func:`prompt_hidden_from`)
        gets ``prompt`` and ``generated_prompt`` blanked as well.

        Args:
            workflow: The persisted workflow to project.
            caller_roles: The caller's effective roles.

        Returns:
            The read view, with tag ids attached.
        """
        versions = await self._versions_for([workflow], caller_roles=caller_roles)
        if not self._published_view(caller_roles):
            return await build_workflow_read(self._workflows, workflow)
        return _without_hidden_prompt(
            published_workflow_read(
                workflow,
                versions.get(workflow.id),
                tag_ids=await self._workflows.tag_ids_for(workflow.id),
            ),
            caller_roles,
        )

    async def to_read_many(
        self, workflows: Sequence[Workflow], *, caller_roles: Collection[str]
    ) -> _ReadList:
        """Project a page of Workflows into read views, reading their tags in one query.

        Applies the same published view as :meth:`to_read`, resolving every
        snapshot the page needs in one further query.

        Args:
            workflows: The persisted records to project.
            caller_roles: The caller's effective roles.

        Returns:
            The read views, in the order they were given.
        """
        by_id = await self._workflows.tag_ids_for_many([x.id for x in workflows])
        versions = await self._versions_for(workflows, caller_roles=caller_roles)
        if not self._published_view(caller_roles):
            return [
                WorkflowRead.from_workflow(x, tag_ids=by_id.get(x.id, []))
                for x in workflows
            ]
        return [
            _without_hidden_prompt(
                published_workflow_read(
                    x, versions.get(x.id), tag_ids=by_id.get(x.id, [])
                ),
                caller_roles,
            )
            for x in workflows
        ]

    async def set_tags(self, workflow_id: str, tag_ids: Sequence[str]) -> Workflow:
        """Replace a Workflow's tag attachments wholesale.

        Args:
            workflow_id: Identifier of the workflow to retag.
            tag_ids: Ids of the tags it should carry.

        Returns:
            The workflow, unchanged apart from its attachments.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForeignKeyViolationError: If any id does not name a tag of this
                tenant.
        """
        return await self._workflows.set_tags(workflow_id, tag_ids)

    async def update(
        self, workflow_id: str, data: WorkflowUpdate, *, caller: User
    ) -> Workflow:
        """Apply a partial update to a Workflow, authorizing the acting user.

        Editing a ``published`` workflow moves it to ``modified``, so runs keep
        using the snapshot taken at publish time until it is published again.
        An update that sets no fields changes nothing and leaves the status
        alone.

        ``generated_prompt`` may only be changed by a ``super_admin``
        (see :class:`~models.workflow.WorkflowUpdate`); every other field
        stays open to any caller who reached this route (gated to the
        ``developer`` role at the router).

        Args:
            workflow_id: Identifier of the workflow to update.
            data: Fields to update.
            caller: The authenticated user performing the update.

        Returns:
            The updated Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            ForbiddenError: If the update would change ``generated_prompt``
                and the caller is not a super admin.
        """
        current = await self.get(workflow_id)
        update = data.model_dump(exclude_unset=True)
        if (
            "generated_prompt" in update
            and update["generated_prompt"] != current.generated_prompt
            # Direct roles, not effective ones: this asks only about
            # ``super_admin``, which a user group can never grant.
            and not has_any_role(caller.roles, Role.super_admin)
        ):
            raise ForbiddenError("Only a super admin can edit the generated prompt")
        updated = await self._workflows.update(workflow_id, data, user_id=caller.id)
        if not update:
            return updated
        await self._workflows.mark_modified(workflow_id, user_id=caller.id)
        # Re-read after the status commit: it expires the instance returned
        # above, and serializing an expired one outside the request's greenlet
        # context would fail.
        return await self.get(workflow_id)

    async def update_internal_notes(
        self, workflow_id: str, notes: str | None, *, user_id: str
    ) -> Workflow:
        """Replace a workflow's internal notes.

        Gated to an ``admin``, ``developer``, or ``reviewer`` at the router.
        The notes are not part of the design, so a ``published`` workflow
        stays ``published``.

        Args:
            workflow_id: Identifier of the workflow.
            notes: The new notes; ``None`` or an empty string clears them.
            user_id: ID of the acting user.

        Returns:
            The updated Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
        """
        await self.get(workflow_id)
        return await self._workflows.set_internal_notes(
            workflow_id, notes, user_id=user_id
        )

    async def delete(self, workflow_id: str) -> None:
        """Delete a Workflow.

        Args:
            workflow_id: Identifier of the workflow to delete.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
        """
        await self._workflows.delete(workflow_id)

    async def _resolve_mocks(
        self, mock_ids: Sequence[str]
    ) -> builtins.list[MCPToolMock]:
        """Resolve the tool mocks a run asked for, rejecting any that is missing.

        A missing id is an error rather than a silent omission: dropping it
        would start a run the caller believes is stubbed and that would in fact
        perform the tool's real side effects.

        Args:
            mock_ids: Ids of the mocks the run should apply. Duplicates collapse.

        Returns:
            The resolved mocks.

        Raises:
            ForeignKeyViolationError: If any id names no mock in this tenant.
        """
        resolved: builtins.list[MCPToolMock] = []
        for mock_id in dict.fromkeys(mock_ids):
            mock = await self._mocks.get(mock_id)
            if mock is None:
                raise ForeignKeyViolationError("MCPToolMock", mock_id)
            resolved.append(mock)
        return resolved

    async def execute(
        self,
        workflow_id: str,
        *,
        caller: User,
        caller_roles: Collection[str],
        tool_mock_ids: Sequence[str] = (),
        design_source: WorkflowDesignSource = WorkflowDesignSource.published,
    ) -> WorkflowExecutionRead:
        """Start a workflow run by creating a WorkflowExecution with its tasks.

        Resolves the workflow and its skill, records a new WorkflowExecution
        pinned to the skill's currently published revision, copies the
        workflow's task templates into the session as ``pending``
        WorkflowTasks (dependency edges and tool bindings included), so later
        template edits never affect this run, and copies the workflow's
        current tag ids onto the execution as a one-time snapshot (see
        :mod:`models.tag`) — later retagging the workflow, or deleting it,
        never changes what this run shows. The ADK session is created
        lazily on the first agent call, which starts executing immediately —
        the tasks were approved by publishing the workflow (or, for a
        ``developer``/``super_admin`` caller, is still being tested pre-publish).

        A ``modified`` workflow runs its **last published version** by default:
        name, description, and task templates all come from the snapshot taken
        at publish time, not from the edited live rows. Publishing again is what
        promotes the edits into runs. A ``developer`` may instead ask for
        :attr:`~models.workflow.WorkflowDesignSource.live` to try the edits out
        before committing to them; nobody else may, since for every other role
        the unpublished design does not exist (see :meth:`to_read`).

        A run is a **draft run** when the workflow is still ``draft``, or when it
        was asked to run the live design of a ``modified`` one — either way it
        executes a design nobody has approved. Such a run is recorded with
        ``is_draft=True`` and stays so for life: publishing the workflow later
        does not reclassify it. ``repositories/metrics.py`` excludes draft runs
        from every operations metric so pre-publish test data does not skew
        them.

        A draft run may also stub some of its tools: ``tool_mock_ids`` names
        :class:`~models.mcp_tool_mock.MCPToolMock` records, and what each one
        currently says is **copied onto the run** rather than referenced, so
        editing or deleting a mock afterwards can never turn a stubbed call back
        into a real one. Mocks are rejected outright for any other run: one that
        quietly did nothing while looking real would be worse than no run.

        No cloning happens here: the skill's repository was published into the
        shared store when it was registered (and re-published by each pull), so
        a run only has to name the revision it starts against. A skill with no
        published revision — its clone is still running, or it failed — cannot
        be run at all.

        Args:
            workflow_id: Identifier of the workflow to execute.
            caller: The authenticated user starting the run.
            caller_roles: The caller's effective roles — direct grants plus
                everything inherited from their groups. A ``draft`` workflow is
                only runnable when they hold the ``developer`` role
                (``super_admin`` bypasses via
                :func:`~models.user.has_any_role`); ``published`` and
                ``modified`` workflows are runnable by any caller who reached
                this route (role-gated to ``requester``/``developer`` at the
                router). ``developer`` is also what ``design_source=live``
                requires.
            tool_mock_ids: Ids of the tool mocks this run should apply. Only a
                draft run may be given any.
            design_source: Which design a ``modified`` workflow should run —
                see :class:`~models.workflow.WorkflowDesignSource`.

        Returns:
            The created execution, with its tag ids attached.

        Raises:
            NotFoundError: If the workflow or its skill does not exist.
            ForbiddenError: If a non-``developer`` asks for the live design.
            WorkflowNotRunnableError: If the workflow is neither ``published``
                nor ``modified`` (and, for a non-``developer`` caller, not
                ``draft`` either), has no task templates, has templates whose
                dependencies form a cycle or are missing, is not ``modified``
                while ``design_source`` asks for the live design, or is not a
                draft run while ``tool_mock_ids`` asks for mocks.
            ForeignKeyViolationError: If a requested mock does not exist.
            SkillNotReadyError: If the skill has no published revision yet.
            LlmNotConfiguredError: If the tenant has no LLM to run it on.
        """
        workflow = await self.get(workflow_id)
        runnable = workflow.status in (
            WorkflowStatus.published,
            WorkflowStatus.modified,
        ) or (
            workflow.status is WorkflowStatus.draft
            and has_any_role(caller_roles, Role.developer)
        )
        if not runnable:
            raise WorkflowNotRunnableError(
                workflow_id, "only published workflows can be executed"
            )
        live = design_source is WorkflowDesignSource.live
        if live and not has_any_role(caller_roles, Role.developer):
            raise ForbiddenError(
                "Only developers can run a workflow's unpublished design"
            )
        if live and workflow.status is not WorkflowStatus.modified:
            raise WorkflowNotRunnableError(
                workflow_id,
                "only a modified workflow has an unpublished design to run",
            )
        is_draft = workflow.status is WorkflowStatus.draft or live
        if tool_mock_ids and not is_draft:
            raise WorkflowNotRunnableError(
                workflow_id, "tool mocks are only available for draft runs"
            )
        tool_mocks = [
            snapshot_mock(m) for m in await self._resolve_mocks(tool_mock_ids)
        ]
        skill = await self._skills.get(workflow.agent_skill_id)
        if skill is None:
            raise NotFoundError("AgentSkill", workflow.agent_skill_id)
        if skill.commit_sha is None:
            raise SkillNotReadyError(skill.id)
        # A run its tenant has no LLM for would only sit there failing.
        await self._llms.ensure_configured(workflow.tenant_id)
        name, prompt, templates, version_number = await self._resolve_design(
            workflow, design_source=design_source
        )
        if not templates:
            raise WorkflowNotRunnableError(workflow_id, "it has no task templates")
        # Approvals reach a task along its dependencies, so a run missing one
        # could call tools nobody approved. Refused before anything is written.
        ordered_templates = _topo_order(templates)
        if len(ordered_templates) < len(templates):
            raise WorkflowNotRunnableError(
                workflow_id,
                "its task templates depend on each other in a cycle, or on one "
                "that is missing",
            )

        user = caller.id or "user"
        session_id = str(uuid.uuid4())

        # Read before `execution_repo.create` below commits: that commit expires
        # every object on the shared session, and `workflow` is not re-read
        # afterward the way `execution` is (see the re-read below), so touching
        # `workflow.id` again after it would need a synchronous refresh outside
        # the request's greenlet context.
        workflow_tag_ids = await self._workflows.tag_ids_for(workflow.id)
        execution_create = WorkflowExecutionCreate(
            session_id=session_id,
            name=self._generate_execution_name(name),
            prompt=prompt,
            agent_skill_id=skill.id,
            agent_skill_name=skill.name,
            agent_skill_repo_url=skill.repo_url,
            agent_skill_repo_path=skill.repo_path,
            agent_skill_commit_sha=skill.commit_sha,
            initiator_id=user,
            workflow_version=version_number,
        )
        execution = await self._execution_repo.create(
            execution_create,
            workflow_id=workflow.id,
            user_id=user,
            is_draft=is_draft,
            tool_mocks=tool_mocks,
        )
        # Captured before set_tags commits (which expires `execution`, per the
        # note on the re-read below) rather than read off `execution` again.
        execution_id = execution.id
        await self._execution_repo.set_tags(execution_id, workflow_tag_ids)

        # Copy the task templates in dependency order, remapping template ids to the
        # freshly created task ids so the edges land on the copies.
        template_to_task: dict[str, str] = {}
        for template in ordered_templates:
            task = await self._tasks.create(
                WorkflowTaskCreate(
                    workflow_execution_id=execution_id,
                    title=template.title,
                    description=template.description,
                    status=WorkflowTaskStatus.pending,
                    depends_on_ids=[
                        template_to_task[dep_id] for dep_id in template.depends_on_ids
                    ],
                    tool_bindings=template.tool_bindings,
                    data_schema_id=template.data_schema_id,
                    data_field_keys=template.data_field_keys,
                ),
                user_id=user,
            )
            template_to_task[template.id] = task.id
        # The run starts on the server, not when someone opens its chat. Queued
        # before the root tasks are assigned: assigning work to an idle session
        # queues a note naming it, which would take the kickoff's place.
        await self._sessions.ensure_main(
            execution_id=execution_id, session_id=session_id, user_id=user
        )
        await queue_input(
            self._sessions,
            session_id,
            SessionInput(kind="message", text=EXECUTION_KICKOFF_PROMPT, sender_id=user),
            user_id=user,
        )
        # Assign the root tasks now, so the agent's first turn already finds
        # work marked as its own -- and further roots forked to run alongside.
        await assign_runnable_tasks(
            tasks=self._tasks,
            sessions=self._sessions,
            execution_id=execution_id,
            main_session_id=session_id,
            run_tasks=await self._tasks.list(
                limit=len(template_to_task),
                offset=0,
                workflow_execution_id=execution_id,
            ),
            acting_user_id=user,
        )
        # Re-read after the last commit: each task commit on the shared request
        # session expires the ``execution`` instance, and serializing an expired one
        # outside the request's greenlet context would fail.
        created = await self._execution_repo.get(execution_id)
        if created is None:  # pragma: no cover - just created above
            raise NotFoundError("WorkflowExecution", execution_id)
        return WorkflowExecutionRead.from_execution(
            created,
            tag_ids=workflow_tag_ids,
            hide_prompt=prompt_hidden_from(caller_roles),
        )

    def _generate_execution_name(self, name: str) -> str:
        """Build a WorkflowExecution name from the workflow name plus a random suffix.

        Appends a 6-character lowercase hex suffix so repeated runs of the same
        workflow stay distinguishable in the executions list; the timestamp
        itself is already available via ``createdAt``.

        Args:
            name: The workflow (or published snapshot) name to base the run's
                name on.

        Returns:
            The trimmed name followed by a ``-`` and a random hex suffix.
        """
        return f"{name.strip()}-{secrets.token_hex(3)}"

    async def _resolve_design(
        self,
        workflow: Workflow,
        *,
        design_source: WorkflowDesignSource = WorkflowDesignSource.published,
    ) -> tuple[str, str | None, _SnapshotTemplateList, int | None]:
        """Return the name, prompt, task templates, and version a run should use.

        A ``modified`` workflow runs its last published snapshot unless the
        caller asked for :attr:`~models.workflow.WorkflowDesignSource.live`;
        every other status runs the live rows (for ``published`` the two are
        identical by construction, so the run is still attributed to the
        latest version). A ``modified`` workflow without a snapshot should not
        exist — the status is only reachable from ``published``, which always
        writes one — so that case is logged and falls back to the live task
        templates rather than refusing to run.

        Args:
            workflow: The workflow being executed.
            design_source: Which design to resolve. Only meaningful while the
                workflow is ``modified``; the caller has already rejected
                ``live`` for any other status.

        Returns:
            The workflow name, prompt, and task templates to copy, and

            the published version they came from — ``None`` when they are a
            design no version recorded (a draft run).
        """
        if (
            workflow.status is WorkflowStatus.modified
            and design_source is WorkflowDesignSource.published
        ):
            version = await self._versions.get(workflow.id)
            if version is not None:
                return (
                    version.name,
                    version.prompt,
                    parse_templates(version),
                    version.version,
                )
            logger.warning(
                "Workflow %s is 'modified' but has no published snapshot; "
                "running its current task templates instead.",
                workflow.id,
            )
        version_number = None
        if workflow.status is WorkflowStatus.published:
            latest = await self._versions.get(workflow.id)
            version_number = latest.version if latest else None
        live = await self._templates.list(
            limit=MAX_TASK_TEMPLATES, offset=0, workflow_id=workflow.id
        )
        return (
            workflow.name,
            workflow.effective_prompt,
            [snapshot_template(t) for t in live],
            version_number,
        )

    async def discard_changes(self, workflow_id: str, *, user_id: str) -> Workflow:
        """Drop a ``modified`` workflow's edits and restore its published version.

        Rewrites the workflow's task templates from the snapshot taken at
        publish time (reusing the original template IDs), restores the name and
        description recorded alongside them, and returns the workflow to
        ``published``. Runs already started are untouched — they copied their
        task templates when they began.

        Args:
            workflow_id: Identifier of the workflow to restore.
            user_id: ID of the user discarding the changes.

        Returns:
            The restored Workflow, back in ``published``.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            WorkflowNotModifiedError: If the workflow has no unpublished
                changes — it is not ``modified``, or has no snapshot to
                restore.
            ForeignKeyViolationError: If the snapshot binds an MCP tool on a
                server that has since been deleted.
        """
        workflow = await self.get(workflow_id)
        if workflow.status is not WorkflowStatus.modified:
            raise WorkflowNotModifiedError(workflow_id)
        version = await self._versions.get(workflow_id)
        if version is None:  # pragma: no cover - unreachable via publish
            raise WorkflowNotModifiedError(workflow_id)
        await self._write_back(workflow_id, version, user_id=user_id)
        return await self._workflows.set_status(
            workflow_id, WorkflowStatus.published, user_id=user_id
        )

    async def _write_back(
        self, workflow_id: str, version: WorkflowPublishedVersion, *, user_id: str
    ) -> None:
        """Overwrite a workflow's live design with a published snapshot.

        Rewrites the task templates (reusing the snapshot's template IDs) and
        restores the name and description recorded alongside them. The status
        is left to the caller.

        Args:
            workflow_id: Identifier of the workflow to overwrite.
            version: The snapshot to write back.
            user_id: ID of the user performing the write.

        Raises:
            ForeignKeyViolationError: If the snapshot binds an MCP tool on a
                server that has since been deleted.
        """
        # Capture before the commits below: each commit on the shared request
        # session expires loaded instances, and a plain attribute read on an
        # expired instance fails outside an explicit refresh.
        name = version.name
        description = version.description
        prompt = version.prompt
        templates = parse_templates(version)

        await self._templates.replace_all_for_workflow(
            workflow_id, templates, user_id=user_id
        )
        await self._workflows.update(
            workflow_id,
            # The snapshot holds the resolved prompt, so it comes back as the
            # override; the generated one is left as it is.
            WorkflowUpdate(name=name, description=description, prompt=prompt),
            user_id=user_id,
        )

    async def list_versions(
        self,
        workflow_id: str,
        *,
        caller_roles: Collection[str],
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> builtins.list[WorkflowVersionRead]:
        """Return a page of a workflow's version history.

        Every published version is listed, newest first unless ``sort`` says
        otherwise. The router opens this to an ``admin``, ``developer``, or
        ``reviewer`` only; each version's ``prompt`` still follows
        :func:`prompt_hidden_from` for any other caller.

        Args:
            workflow_id: Identifier of the workflow.
            caller_roles: The caller's effective roles, for the draft
                visibility rule of :meth:`get_for_read`.
            limit: Maximum number of versions to return.
            offset: Number of versions to skip.
            sort: Ordering instructions applied to the query.
            filters: Field filters applied to the query.

        Returns:
            The requested page of versions, without their task templates.

        Raises:
            NotFoundError: If the workflow does not exist or is hidden from
                the caller.
        """
        await self.get_for_read(workflow_id, caller_roles=caller_roles)
        hide_prompt = prompt_hidden_from(caller_roles)
        rows = await self._versions.list_versions(
            workflow_id,
            limit=limit,
            offset=offset,
            sort=sort,
            filters=filters,
            hide_prompt=hide_prompt,
        )
        reads = [
            WorkflowVersionRead.model_validate(r, from_attributes=True) for r in rows
        ]
        if hide_prompt:
            for read in reads:
                read.prompt = None
        return reads

    async def restore_version(
        self, workflow_id: str, version: int, *, user_id: str
    ) -> Workflow:
        """Bring an earlier published version back as the workflow's live design.

        The version's name, description, and task templates overwrite the
        live ones, exactly as :meth:`discard_changes` does with the latest
        version. Restoring does **not** publish: the restored design has to be
        published again to reach runs, so the approval publishing stands for
        is never skipped. The status therefore becomes:

        ===================== =============================================
        before                after
        ===================== =============================================
        ``published``,        ``published`` when ``version`` is the latest
        ``modified``          (nothing is left unpublished), else
                              ``modified``
        ``draft``, ``failed`` unchanged
        ``generating``        rejected
        ===================== =============================================

        Args:
            workflow_id: Identifier of the workflow to restore.
            version: Number of the published version to restore.
            user_id: ID of the user restoring it.

        Returns:
            The restored Workflow.

        Raises:
            NotFoundError: If the workflow or the version does not exist.
            WorkflowNotRunnableError: If the design run is still in progress.
            ForeignKeyViolationError: If the version binds an MCP tool on a
                server that has since been deleted.
        """
        workflow = await self.get(workflow_id)
        status = workflow.status
        if status is WorkflowStatus.generating:
            raise WorkflowNotRunnableError(
                workflow_id, "the design run is still in progress"
            )
        snapshot = await self._versions.get_version(workflow_id, version)
        if snapshot is None:
            raise NotFoundError("WorkflowVersion", f"{workflow_id}/v{version}")
        latest = await self._versions.get(workflow_id)
        is_latest = latest is not None and latest.version == version
        await self._write_back(workflow_id, snapshot, user_id=user_id)
        if status in (WorkflowStatus.published, WorkflowStatus.modified):
            status = WorkflowStatus.published if is_latest else WorkflowStatus.modified
        # Always set: the writes above move a ``published`` workflow to
        # ``modified`` on their own, and this puts the intended status back.
        return await self._workflows.set_status(workflow_id, status, user_id=user_id)

    async def deactivate(self, workflow_id: str, *, user_id: str) -> Workflow:
        """Return a published workflow to draft, revoking requester execute access.

        Only ``published`` or ``modified`` workflows can be deactivated. The
        workflow's task templates, description, and any published snapshot are
        left untouched — deactivating only changes ``status``, so the workflow
        can be published again later exactly as it was, and a developer can
        keep executing/adjusting it in the meantime (draft workflows remain
        runnable by developer/super_admin — see :meth:`execute`).

        Args:
            workflow_id: Identifier of the workflow to deactivate.
            user_id: ID of the user deactivating the workflow.

        Returns:
            The deactivated Workflow, now ``draft``.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            WorkflowNotDeactivatableError: If the workflow is not
                ``published`` or ``modified``.
        """
        workflow = await self.get(workflow_id)
        if workflow.status not in (WorkflowStatus.published, WorkflowStatus.modified):
            raise WorkflowNotDeactivatableError(workflow_id)
        return await self._workflows.set_status(
            workflow_id, WorkflowStatus.draft, user_id=user_id
        )


async def skill_agent(
    skill_id: str,
    commit_sha: str | None,
    tenant_id: str,
    *,
    kind: AgentKind,
    skills: AgentSkillRepository,
    skills_store: SkillManager,
    registry: AgentRegistry,
    llms: LlmSettingsResolver,
) -> ADKAgent:
    """Resolve the agent that runs on a pinned revision of a skill.

    Shared by a workflow's design session and a run's sessions. With no
    revision pinned (runs created before the store was revisioned), the
    skill's current one is used. When the pinned revision's directory is gone
    (a wiped volume, or a prune that outran an insert), the skill's current
    revision is the only code left to run, so it falls back to that rather
    than stranding the conversation -- loudly, because it is not the code the
    conversation started with.

    Args:
        skill_id: The skill to run.
        commit_sha: The revision pinned on the workflow or run, if any.
        tenant_id: The tenant whose LLM the agent runs on.
        kind: The agent to resolve: the instruction and toolset.
        skills: Repository holding the skill, scoped to its tenant.
        skills_store: Store locating a skill revision's directory on disk.
        registry: Registry resolving ADK agents per skill revision and kind.
        llms: Resolver of the LLM the tenant runs its agents on.

    Returns:
        The agent.

    Raises:
        SkillNotReadyError: If neither the pinned revision nor the skill's
            current revision is present in the store.
        LlmNotConfiguredError: If the tenant has no LLM to run it on.
    """
    skill = await skills.get(skill_id)
    if skill is None:
        raise SkillNotReadyError(skill_id)

    commit_sha = commit_sha or skill.commit_sha
    if commit_sha is None:
        raise SkillNotReadyError(skill.id)
    skill_dir = skills_store.skill_dir(skill, commit_sha)
    if not skill_dir.exists():
        logger.warning(
            "Skill revision %s of skill %s is missing from the store; "
            "falling back to its current revision %s.",
            commit_sha,
            skill.id,
            skill.commit_sha,
        )
        if skill.commit_sha is None:
            raise SkillNotReadyError(skill.id)
        commit_sha = skill.commit_sha
        skill_dir = skills_store.skill_dir(skill, commit_sha)
        if not skill_dir.exists():
            raise SkillNotReadyError(skill.id)

    return registry.get(
        skill_id,
        commit_sha,
        skill_dir,
        tenant_id=tenant_id,
        llm=await llms.resolve(tenant_id),
        kind=kind,
    )
