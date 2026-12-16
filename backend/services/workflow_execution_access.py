"""Access policy for workflow-execution-scoped operations.

A workflow execution's session (the chat it runs in) is shared between its
initiator and the designated approvers of its approvals (see README "Human
approval"). "Designated approver" covers both destinations an approval can
have: the single user named in ``Approval.approver``, and every member of the
group named in ``Approval.approver_group_id`` who holds the ``approver`` role.
That second half is resolved by
:class:`services.approver_groups.ApproverGroupResolver` and is deliberately
role-filtered -- passing raw group memberships to
``ApprovalRepository.exists_for_approver`` would share the chat with members
who cannot approve anything.

Note that this makes participation *mutable*: adding someone to an approver
group grants them access to every execution that group has ever been asked to
approve, and removing them revokes it, both on the next request. That follows
directly from "any member of the group can resolve it" -- resolving is what the
chat access exists to enable.

Whoever the run asked for input (:mod:`models.input_request`) may read it too,
so they can answer in context. They hold no role and authorize nothing, so that
is all it opens: they pass :meth:`assert_read_access` but not
:meth:`assert_access`, and beyond answering
(``WorkflowExecutionService.send_input``) may only put questions to the
consultation of the session waiting on them (:meth:`assert_may_consult`).

This policy exposes three methods:

- :meth:`assert_read_access` — participants (initiator, designated
  approvers), whoever the run asked for input, super admins, **and plain
  admins** (tenant-scoped, read-only).
  Backs every operation that only reads an execution or its workflow
  session: fetching the record, listing its tasks, and loading chat history.
- :meth:`assert_access` — participants and super admins only, **not**
  admins. Backs the operations that act on the execution: driving its
  agent, and creating/updating/deleting its tasks. An admin can see
  everything :meth:`assert_read_access` allows but cannot act on any of it.
- :meth:`assert_may_consult` — everyone :meth:`assert_access` admits, plus
  whoever the waiting session's open input request is addressed to.

Deletion is authorized separately, by the router's
``require_roles(Role.admin)`` route dependency rather than by this policy —
see ``routers/workflow_executions.py``.

Both reject unrelated third parties with :class:`ForbiddenError` (HTTP
403 ``FORBIDDEN``).

:meth:`assert_access` reads the caller's **direct** roles (``caller.roles``)
rather than their effective ones. It only ever asks about ``super_admin``,
and a :class:`~models.user_group.UserGroup` can never grant that role, so the
two are equivalent here — and reading the column keeps it correct even if
that invariant were ever weakened.
:meth:`assert_read_access` additionally asks about ``admin``, which *can* be
granted through a group, so it takes the caller's **effective** roles
(``caller_roles``, see ``dependencies.auth.EffectiveRolesDep``) as an explicit
parameter instead — matching every other non-``super_admin`` role check in
the codebase (e.g. ``WorkflowService._assert_design_access``).

``WorkflowExecutionService.list`` and ``ApprovalService.list`` apply the same
initiator-or-designated-approver-or-super-admin-or-admin rule (also against
effective roles) to the collection endpoints (``GET /workflow-executions``,
``GET /approvals``), so a caller never sees a record in a list that
:meth:`assert_read_access` would then reject on the single-record read.

Passing :meth:`assert_access` admits a caller to the chat, not to every task in
it. A designated approver's part is their approval; the input forms the agent
renders are the initiator's to fill in, or whoever's the form is addressed to, so
:meth:`services.workflow_execution.WorkflowExecutionService.send_input` rejects a
form answer from anyone else -- super admins included, matching
``ApprovalService.resolve``.
"""

from collections.abc import Collection

from models.user import Role, User, has_any_role
from repositories.approval import ApprovalRepository
from repositories.exceptions import ForbiddenError
from repositories.input_request import InputRequestRepository
from services.approver_groups import ApproverGroupResolver


class WorkflowExecutionAccessPolicy:
    """Decides whether a user may operate on a given workflow execution."""

    def __init__(
        self,
        approvals: ApprovalRepository,
        approver_groups: ApproverGroupResolver,
        input_requests: InputRequestRepository,
    ) -> None:
        """Initialize the policy.

        Args:
            approvals: Repository used to look up whether the caller is a
                designated approver of any approval in the execution.
            approver_groups: Resolver for the groups the caller counts as an
                eligible approver for, so an approval addressed to a group
                admits its eligible members the same way a directly addressed
                one admits its named user.
            input_requests: Repository used to look up whether the run asked
                the caller for input.
        """
        self._approvals = approvals
        self._approver_groups = approver_groups
        self._input_requests = input_requests

    async def approver_group_ids(
        self, caller: User, caller_roles: Collection[str] | None = None
    ) -> tuple[str, ...]:
        """Return the groups whose approvals ``caller`` may act on.

        Exposed so the collection endpoints can apply the same rule as the
        single-record checks: ``WorkflowExecutionService.list`` needs the ids to
        build its visibility filter, and duplicating the resolver there would
        let the two drift apart.

        Args:
            caller: The authenticated user being authorized.
            caller_roles: The caller's already-resolved effective roles, when
                available; omitting them costs one extra query.

        Returns:
            The caller's eligible approver group ids, empty when they hold no
            ``approver`` role.
        """
        return await self._approver_groups.group_ids_for(caller, caller_roles)

    async def assert_access(
        self, execution_id: str, owner_id: str, caller: User
    ) -> None:
        """Reject callers who are neither the initiator, an approver, nor a super admin.

        Stricter than :meth:`assert_read_access`: a plain ``admin`` does
        **not** pass here, nor does someone only asked for input.
        Used to authorize operations that act on the execution rather than
        merely read it -- driving its agent, and creating/updating/deleting
        its tasks.

        Checks are ordered cheapest first: the initiator (the common case —
        e.g. the chat page polling messages every 10 seconds) and super admins pass
        without any query; only other callers pay one indexed ``EXISTS`` query
        against the approvals table.

        Args:
            execution_id: Identifier of the workflow execution being operated on.
            owner_id: The execution initiator's user ID (``WorkflowExecution.initiator_id``).
            caller: The authenticated user performing the operation.

        Raises:
            ForbiddenError: If the caller is not the execution's initiator,
                not a designated approver of any approval in the execution,
                and not a super admin.
        """
        if caller.id == owner_id:
            return
        if has_any_role(caller.roles, Role.super_admin):
            return
        if await self._approvals.exists_for_approver(
            execution_id,
            caller.id,
            group_ids=await self._approver_groups.group_ids_for(caller),
        ):
            return
        raise ForbiddenError(
            "Only the execution initiator or a designated approver can access "
            "this workflow execution"
        )

    async def assert_read_access(
        self,
        execution_id: str,
        owner_id: str,
        caller: User,
        caller_roles: Collection[str],
    ) -> None:
        """Reject callers with no read access to the execution or its session.

        The read-only counterpart of :meth:`assert_access`: extends the same
        initiator-or-designated-approver-or-super-admin bypass to plain
        ``admin`` users, who may view (but, per :meth:`assert_access`, not
        drive or modify) any execution in their tenant. Backs the operations
        that only read the execution or its workflow session: fetching the
        record, listing its tasks, and loading chat history. The agent-run
        endpoint deliberately stays on the stricter :meth:`assert_access`
        instead of this method.

        Checks are ordered cheapest first, same as :meth:`assert_access`.

        Args:
            execution_id: Identifier of the workflow execution being read.
            owner_id: The execution initiator's user ID (``WorkflowExecution.initiator_id``).
            caller: The authenticated user performing the read.
            caller_roles: The caller's effective roles — direct grants plus
                everything inherited from their groups — since ``admin``,
                unlike ``super_admin``, can be group-granted.

        Raises:
            ForbiddenError: If the caller is not the execution's initiator,
                not a designated approver of any approval in the execution,
                was not asked for input by it, and holds neither ``admin`` nor
                ``super_admin``.
        """
        if caller.id == owner_id:
            return
        if has_any_role(caller_roles, Role.super_admin, Role.admin):
            return
        if await self._approvals.exists_for_approver(
            execution_id,
            caller.id,
            group_ids=await self._approver_groups.group_ids_for(caller, caller_roles),
        ):
            return
        if await self._input_requests.exists_for_recipient(execution_id, caller.id):
            return
        raise ForbiddenError(
            "Only the execution initiator, a designated approver, someone asked "
            "for input, or an admin can access this workflow execution"
        )

    async def assert_may_consult(
        self, execution_id: str, owner_id: str, caller: User, waiting_session_id: str
    ) -> None:
        """Reject callers who may not use the consultation of a waiting session.

        Someone asked for input may ask about the request while it is open,
        which :meth:`assert_access` alone would refuse them. Checks are ordered
        cheapest first, same as there.

        Args:
            execution_id: Identifier of the workflow execution.
            owner_id: The execution initiator's user ID.
            caller: The authenticated user asking the question.
            waiting_session_id: The session the consultation is opened from.

        Raises:
            ForbiddenError: If the caller is neither admitted by
                :meth:`assert_access` nor the recipient of the session's open
                input request.
        """
        if caller.id == owner_id or has_any_role(caller.roles, Role.super_admin):
            return
        request = await self._input_requests.pending_for_session(waiting_session_id)
        if request is not None and await self._input_requests.may_answer(
            request.id, caller.id
        ):
            return
        await self.assert_access(execution_id, owner_id, caller)
