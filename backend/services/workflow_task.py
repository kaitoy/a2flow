"""Use case service for WorkflowTask resources.

Wraps the :class:`WorkflowTaskRepository` with the business rules the router
needs: raising :class:`NotFoundError` when a task is missing and authorizing
every operation against the task's parent workflow execution. A run's task list
is fixed at execute time (copied from the workflow's published templates), so
this service exposes only ``get``, ``list``, and ``update`` -- there is no
create or delete path, and ``update`` touches only ``status`` / ``error_kind`` /
``error_message``
(titles, descriptions, dependency edges and tool bindings are immutable once a
task exists). Reading a task (``get``) is open to the execution's initiator, a
designated approver of it, a super admin, or a plain admin (read-only,
tenant-scoped); updating one is restricted to the initiator or a super admin -- a
designated approver or a plain admin cannot mutate tasks, just as neither may
drive an execution's agent (``WorkflowExecutionAccessPolicy.assert_access``).
Changing a task's ``status`` is further restricted: the initiator may change any
task's, but a ``super_admin`` only that of a task no approval governs (the task
an approval names, and every task downstream of it up to the next approval, are
governed -- :mod:`infrastructure.approval_scope`), mirroring
``ApprovalService.resolve``'s no-bypass rule once an approval is in play. The
execution agent's ``update_workflow_task`` tool applies the same rule to the
chat-driven path.

A status change that can finish the parent run also re-runs the shared
completion bookkeeping in :mod:`services.workflow_execution_completion`, so a
run driven through this endpoint ends up in the same terminal state as one
driven by the agent's own task tools. A write that starts or finishes a task
likewise settles its MCP tool certificate (:meth:`WorkflowTaskService._settle_certificate`),
for the same reason: a task started from here has to end up able to call its
tools, exactly as one the agent started does.
"""

from collections.abc import Collection, Sequence

from infrastructure.approval_scope import (
    active_approval_by_task,
    governing_approvals,
    may_change_governed_task_status,
)
from models.user import Role, User, has_any_role
from models.workflow_execution import WorkflowExecution
from models.workflow_task import (
    WorkflowTaskRead,
    WorkflowTaskStatus,
    WorkflowTaskUpdate,
)
from repositories.approval import ApprovalRepository
from repositories.exceptions import (
    DataRecordValidationError,
    ForbiddenError,
    NotFoundError,
)
from repositories.execution_session import ExecutionSessionRepository
from repositories.query import FilterSpec, SortSpec
from repositories.workflow_execution import WorkflowExecutionRepository
from repositories.workflow_task import WorkflowTaskRepository
from services.data_record import DataCollector
from services.mcp_tool_certificate import McpToolCertificateService
from services.notification_dispatch import NotificationDispatcher
from services.workflow_execution_access import WorkflowExecutionAccessPolicy
from services.workflow_execution_completion import evaluate_completion

#: Upper bound on how many of a run's tasks the approval-scope check reads.
#: Mirrors ``infrastructure.mcp_policies._MAX_TASKS``.
_MAX_TASKS = 1000


class WorkflowTaskService:
    """Application service orchestrating WorkflowTask operations."""

    def __init__(
        self,
        repo: WorkflowTaskRepository,
        execution_repo: WorkflowExecutionRepository,
        access: WorkflowExecutionAccessPolicy,
        approvals: ApprovalRepository,
        notifications: NotificationDispatcher,
        certificates: McpToolCertificateService,
        sessions: ExecutionSessionRepository,
        collector: DataCollector,
    ) -> None:
        """Initialize the service.

        Args:
            repo: Repository providing WorkflowTask persistence.
            execution_repo: Repository used to resolve a task's parent execution for
                the access check.
            access: Policy restricting task operations to the execution initiator
                and super admins, with designated approvers, whoever the run
                asked for input, and admins read-only.
            approvals: Repository used to read the run's approvals so the
                status-change guard can tell whether one governs the task being
                advanced.
            notifications: Dispatcher the shared completion bookkeeping uses to
                emit the one-shot ``execution_completed`` notification.
            certificates: Service issuing a task's MCP tool certificate when it
                starts and revoking it when it finishes, so a run driven through
                these endpoints carries the same signed authority as one the
                agent drives itself.
            sessions: Repository holding the run's ADK sessions, which the
                shared completion bookkeeping assigns newly runnable tasks to.
            collector: Knows what data a task still has to collect.
        """
        self._repo = repo
        self._execution_repo = execution_repo
        self._access = access
        self._approvals = approvals
        self._notifications = notifications
        self._certificates = certificates
        self._sessions = sessions
        self._collector = collector

    async def _evaluate_completion(
        self, execution_id: str, acting_user_id: str
    ) -> None:
        """Re-evaluate whether the parent run has finished after a task write.

        Delegates to the rule shared with the agent's task tools so a run
        driven through the REST endpoints reaches the same terminal ``status``,
        ``finished_at``, and completion notification as one driven by the agent.

        Args:
            execution_id: Primary key of the task's parent workflow execution.
            acting_user_id: The caller performing the write, recorded on any
                task the shared rule skips as a blocked dependent of a failed
                one.
        """
        await evaluate_completion(
            executions=self._execution_repo,
            tasks=self._repo,
            sessions=self._sessions,
            notifications=self._notifications,
            execution_id=execution_id,
            acting_user_id=acting_user_id,
        )

    async def _get_or_404(self, task_id: str) -> WorkflowTaskRead:
        """Return the WorkflowTask with the given ID, without authorization.

        Args:
            task_id: Identifier of the task to fetch.

        Returns:
            The matching WorkflowTask.

        Raises:
            NotFoundError: If no task exists with the given ID.
        """
        task = await self._repo.get(task_id)
        if task is None:
            raise NotFoundError("WorkflowTask", task_id)
        return task

    async def _assert_execution_access(
        self, execution_id: str, caller: User, caller_roles: Collection[str]
    ) -> None:
        """Authorize the caller to read a task's parent workflow execution.

        Read-only: also admits a plain admin in the caller's tenant. Used by
        :meth:`get` only -- :meth:`create`/:meth:`update`/:meth:`delete` go
        through :meth:`_assert_execution_write_access` instead, which does
        not.

        Args:
            execution_id: Identifier of the parent workflow execution.
            caller: The authenticated user performing the task operation.
            caller_roles: The caller's effective roles, including any
                inherited from their groups.

        Raises:
            NotFoundError: If the parent execution does not exist (so a missing
                parent surfaces as 404 before any 403).
            ForbiddenError: If the caller is neither the execution initiator, a
                designated approver of the execution, nor holds ``admin`` or
                ``super_admin``.
        """
        execution = await self._execution_repo.get(execution_id)
        if execution is None:
            raise NotFoundError("WorkflowExecution", execution_id)
        await self._access.assert_read_access(
            execution_id, execution.initiator_id, caller, caller_roles
        )

    async def _assert_execution_write_access(
        self, execution_id: str, caller: User
    ) -> WorkflowExecution:
        """Authorize the caller to update a task, returning its execution.

        Stricter than :meth:`_assert_execution_access`: only the execution
        initiator or a super admin passes here, not a designated approver or a
        plain admin -- mirroring ``WorkflowExecutionService.send_input``.

        Args:
            execution_id: Identifier of the parent workflow execution.
            caller: The authenticated user performing the task mutation.

        Returns:
            The parent workflow execution.

        Raises:
            NotFoundError: If the parent execution does not exist (so a missing
                parent surfaces as 404 before any 403).
            ForbiddenError: If the caller is neither the execution initiator nor
                a super admin.
        """
        execution = await self._execution_repo.get(execution_id)
        if execution is None:
            raise NotFoundError("WorkflowExecution", execution_id)
        self._access.assert_access(execution.initiator_id, caller)
        return execution

    async def _assert_status_change_allowed(
        self, task: WorkflowTaskRead, initiator_id: str, caller: User
    ) -> None:
        """Restrict a ``status`` transition to the initiator, or a super admin on an ungoverned task.

        The run's initiator may change any task's status. A ``super_admin`` may
        only for a task no approval governs, since once an approval is in play
        the "only the addressee decides" invariant holds for them too, matching
        ``ApprovalService.resolve``.

        "Governs" follows :mod:`infrastructure.approval_scope`: an approval
        covers the task it names and every task downstream of it up to the next
        approval. The execution agent's ``update_workflow_task`` tool applies
        the same rule to the chat-driven path.

        Args:
            task: The task whose ``status`` is being changed.
            initiator_id: The user who started the task's run.
            caller: The authenticated user performing the update.

        Raises:
            ForbiddenError: If the caller is neither the execution initiator nor,
                for a task no approval governs, a super admin.
        """
        if caller.id == initiator_id:
            return  # Always allowed: skip loading the run's graph.
        tasks = await self._repo.list(
            limit=_MAX_TASKS,
            offset=0,
            workflow_execution_id=task.workflow_execution_id,
        )
        approvals = await self._approvals.list_for_execution(task.workflow_execution_id)
        governing = governing_approvals(tasks, active_approval_by_task(approvals))
        if may_change_governed_task_status(
            caller_id=caller.id,
            initiator_id=initiator_id,
            caller_is_super_admin=has_any_role(caller.roles, Role.super_admin),
            governed=bool(governing.get(task.id)),
        ):
            return
        raise ForbiddenError(
            "Only the execution initiator can change the status of a task an "
            "approval covers"
        )

    async def get(
        self, task_id: str, *, caller: User, caller_roles: Collection[str]
    ) -> WorkflowTaskRead:
        """Return the WorkflowTask with the given ID.

        Read-only: also passes a plain ``admin`` in the caller's tenant --
        see :meth:`_assert_execution_access`.

        Args:
            task_id: Identifier of the task to fetch.
            caller: The authenticated user requesting the task.
            caller_roles: The caller's effective roles, including any
                inherited from their groups.

        Returns:
            The matching WorkflowTask.

        Raises:
            NotFoundError: If no task exists with the given ID.
            ForbiddenError: If the caller may not read the task's execution.
        """
        task = await self._get_or_404(task_id)
        await self._assert_execution_access(
            task.workflow_execution_id, caller, caller_roles
        )
        return task

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[WorkflowTaskRead]:
        """Return WorkflowTasks across every execution in the acting tenant.

        No per-row ownership check: reserved for the ``admin``-gated flat
        ``GET /workflow-tasks`` route, which authorizes by role alone (see
        ``McpToolInvocationService.list``) rather than the per-execution
        participant check :meth:`get` applies -- a plain admin cannot reach
        this method through any other route.

        Args:
            limit: Maximum number of records to return.
            offset: Number of records to skip.
            sort: Sort fields, defaulting to ``created_at`` then ``id``.
            filters: Filter predicates, e.g. ``id:in:`` for name resolution.

        Returns:
            The matching WorkflowTasks.
        """
        return await self._repo.list(
            limit=limit, offset=offset, sort=sort, filters=filters
        )

    async def update(
        self, task_id: str, data: WorkflowTaskUpdate, *, caller: User
    ) -> WorkflowTaskRead:
        """Apply a partial update to a WorkflowTask.

        Only ``status`` / ``error_kind`` / ``error_message`` are updatable — a
        run's task list is fixed at execute time, so titles, descriptions,
        dependency edges and tool bindings cannot be changed here (nor can a
        task be created or deleted through the REST API). Changing ``status`` is
        further restricted for a super admin to the tasks no approval covers, on
        top of the general execution-access check — see
        :meth:`_assert_status_change_allowed`.

        Once the write lands, the parent run's completion is re-evaluated, so a
        run finished through this endpoint reaches the same terminal state as
        one finished by the agent.

        Args:
            task_id: Identifier of the task to update.
            data: Fields to update.
            caller: The authenticated user performing the update.

        Returns:
            The updated WorkflowTask.

        Raises:
            NotFoundError: If no task exists with the given ID.
            DataRecordValidationError: If the task is completed before the data
                it collects is there.
            ForbiddenError: If the caller may not act on the task's execution
                (a designated approver and a plain admin are rejected, see
                :meth:`_assert_execution_write_access`), or is a super admin
                changing ``status`` on a task an approval covers.
        """
        task = await self._get_or_404(task_id)
        execution = await self._assert_execution_write_access(
            task.workflow_execution_id, caller
        )
        if data.status is not None and data.status != task.status:
            await self._assert_status_change_allowed(
                task, execution.initiator_id, caller
            )
            if data.status is WorkflowTaskStatus.completed:
                missing = await self._collector.finish(
                    task, execution.tool_mocks, user_id=caller.id
                )
                if missing is not None:
                    raise DataRecordValidationError(missing)
        updated = await self._repo.update(task_id, data, user_id=caller.id)
        await self._settle_certificate(updated, caller)
        await self._evaluate_completion(updated.workflow_execution_id, caller.id)
        return updated

    async def _settle_certificate(self, task: WorkflowTaskRead, caller: User) -> None:
        """Bring the task's tool certificate in line with the status it now has.

        A task that has just started needs one before it can call anything; a
        task that has just finished no longer needs the one it had. Both edges
        are handled here so the two callers below do not each have to remember
        which way the write went, and so a run driven through the REST endpoints
        ends up with the same certificates as one the agent drives through its
        own task tools.

        Args:
            task: The task as it stands after the write.
            caller: The authenticated user who performed the write.
        """
        execution = await self._execution_repo.get(task.workflow_execution_id)
        if execution is not None:
            await self._certificates.issue_for_started_task(
                task, execution, user_id=caller.id
            )
        await self._certificates.revoke_if_task_finished(task, user_id=caller.id)
