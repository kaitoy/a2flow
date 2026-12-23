"""WorkflowExecution repository: Protocol interface and SQLModel-backed implementation."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import ColumnElement, null, or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.locks import advisory_lock
from models.approval import Approval
from models.input_request import InputRequest
from models.tag import WorkflowExecutionTag
from models.workflow_execution import (
    WorkflowExecution,
    WorkflowExecutionCreate,
    WorkflowExecutionStatus,
)
from repositories._integrity import commit_or_translate_user_fk
from repositories._scoped import TenantScopedRepository
from repositories.exceptions import NotFoundError
from repositories.input_request import addressed_to
from repositories.query import (
    ColumnOverride,
    FilterSpec,
    SortSpec,
    apply_filters,
    apply_sort,
)
from repositories.tags import TagLinks

_StrList = list[str]


def participant_clause(
    user_id: str, group_ids: Sequence[str], tenant_id: str | None
) -> ColumnElement[bool]:
    """Narrow executions to the ones a user takes part in.

    Args:
        user_id: The user.
        group_ids: The groups they count as an eligible approver for, already
            role-filtered by
            :class:`services.approver_groups.ApproverGroupResolver`.
        tenant_id: The tenant being read.

    Returns:
        A predicate true for a run they initiated, are a designated approver of
        (any approval status), or were asked for input by
        (:func:`repositories.input_request.addressed_to`).
    """
    approver_of = [col(Approval.approver) == user_id]
    if group_ids:
        approver_of.append(col(Approval.approver_group_id).in_(list(group_ids)))
    return or_(
        col(WorkflowExecution.initiator_id) == user_id,
        col(WorkflowExecution.id).in_(
            select(Approval.workflow_execution_id).where(
                or_(*approver_of), Approval.tenant_id == tenant_id
            )
        ),
        col(WorkflowExecution.id).in_(
            select(InputRequest.workflow_execution_id).where(
                addressed_to(user_id), col(InputRequest.tenant_id) == tenant_id
            )
        ),
    )


class WorkflowExecutionRepository(Protocol):
    """Interface for WorkflowExecution persistence operations."""

    async def get(self, execution_id: str) -> WorkflowExecution | None: ...

    async def get_by_session_id(self, session_id: str) -> WorkflowExecution | None: ...

    async def tag_ids_for(self, execution_id: str) -> _StrList: ...

    async def tag_ids_for_many(
        self, execution_ids: Sequence[str]
    ) -> dict[str, _StrList]: ...

    async def set_tags(self, execution_id: str, tag_ids: Sequence[str]) -> None: ...

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
        hide_prompt: bool = False,
    ) -> list[WorkflowExecution]: ...

    async def create(
        self,
        data: WorkflowExecutionCreate,
        *,
        workflow_id: str,
        user_id: str,
        is_draft: bool = False,
        tool_mocks: Sequence[dict[str, Any]] = (),
    ) -> WorkflowExecution: ...

    async def next_tool_mock_ordinal(self, execution_id: str, key: str) -> int: ...

    async def commit_shas_for_skill(self, agent_skill_id: str) -> set[str]: ...

    async def mark_finished(
        self,
        execution_id: str,
        *,
        status: WorkflowExecutionStatus,
        finished_at: datetime,
    ) -> None: ...

    async def delete(self, execution_id: str) -> None: ...


class SqlWorkflowExecutionRepository(TenantScopedRepository[WorkflowExecution]):
    """SQLModel-backed implementation of WorkflowExecutionRepository."""

    model = WorkflowExecution

    def __init__(
        self,
        session: AsyncSession,
        *,
        tenant_id: str | None,
        access_tag_ids: frozenset[str] | None = None,
    ) -> None:
        """Store the session, the tenant scope, and the tag-attachment helper.

        Args:
            session: The SQLModel session to run queries on.
            tenant_id: Tenant every query is filtered by, or ``None`` for a
                platform-scoped read across every tenant.
            access_tag_ids: Ids of the tags the caller holds through their
                groups, for access control -- see
                :class:`repositories.tags.TagLinks`. An execution copies its
                workflow's tags verbatim, access-control ones included, so a
                caller who has since lost the group carrying one loses the
                execution too -- every read and write here goes through
                :meth:`_get_scoped`, so driving its agent or reading its
                tasks 404s the same way browsing it does, even for its
                initiator or a designated approver -- see
                :meth:`_visibility_clause`.
        """
        super().__init__(session, tenant_id=tenant_id)
        self._tags = TagLinks(
            session,
            WorkflowExecutionTag,
            tenant_id=tenant_id,
            access_tag_ids=access_tag_ids,
        )

    def _visibility_clause(self) -> ColumnElement[bool] | None:
        """Hide executions gated by an access-control tag the caller does not hold."""
        return self._tags.visibility_clause(col(WorkflowExecution.id))

    async def tag_ids_for(self, execution_id: str) -> _StrList:
        """Return the sorted ids of the tags attached to one WorkflowExecution."""
        return await self._tags.for_one(execution_id)

    async def tag_ids_for_many(
        self, execution_ids: Sequence[str]
    ) -> dict[str, _StrList]:
        """Return each WorkflowExecution's sorted tag ids, in one query."""
        return await self._tags.for_many(execution_ids)

    async def set_tags(self, execution_id: str, tag_ids: Sequence[str]) -> None:
        """Replace a WorkflowExecution's tag attachments wholesale.

        Called exactly once, by :meth:`services.workflow.WorkflowService.execute`,
        to copy the ids of the tags its workflow carried at the moment the run
        started (see :mod:`models.tag`). There is no user-facing endpoint that
        calls this afterwards -- a run's tags are a snapshot, not something a
        caller edits directly, so unlike
        :meth:`repositories.workflow.SqlWorkflowRepository.set_tags` this skips
        :meth:`repositories.tags.TagLinks.validate`: the ids already came from
        a workflow's own validated attachments.

        Args:
            execution_id: Id of the execution whose attachments are replaced.
            tag_ids: Ids of the tags it should carry.
        """
        await self._tags.replace(execution_id, tag_ids)
        await self._db.commit()

    async def get(self, execution_id: str) -> WorkflowExecution | None:
        """Return the WorkflowExecution with the given ID, or ``None`` if missing."""
        return await self._get_scoped(execution_id)

    async def get_by_session_id(self, session_id: str) -> WorkflowExecution | None:
        """Return the WorkflowExecution for the given ADK session id, or ``None``.

        The ADK session id (the AG-UI thread id) is stored on
        :attr:`WorkflowExecution.session_id`, which is distinct from the primary
        key. WorkflowTask records reference the primary key, so agent tools use
        this lookup to map the workflow session they run in back to its
        WorkflowExecution PK.

        Args:
            session_id: The ADK session id to look up.

        Returns:
            The matching WorkflowExecution, or ``None`` if no execution has that
            session id.
        """
        stmt = (
            select(WorkflowExecution)
            .where(
                col(WorkflowExecution.session_id) == session_id,
                WorkflowExecution.tenant_id == self._tenant_id,
            )
            .limit(1)
        )
        result = await self._db.exec(stmt)
        return result.first()

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
        hide_prompt: bool = False,
    ) -> list[WorkflowExecution]:
        """Return WorkflowExecutions, defaulting to ``created_at`` descending (newest first).

        Args:
            limit: Maximum number of records.
            offset: Number of records to skip.
            sort: Sort specifications; defaults to ``created_at`` descending.
            filters: Filter specifications applied as a conjunction.
            visible_to_user_id: If given, restricts results to executions this
                user initiated, is a designated approver of (any approval
                status), or was asked for input by
                (:func:`repositories.input_request.addressed_to`); ``None``
                (the default) returns every execution in the tenant, unscoped.
            visible_to_group_ids: The groups the caller counts as an eligible
                approver for, already role-filtered by
                :class:`services.approver_groups.ApproverGroupResolver`. An
                execution holding an approval addressed to one of them is
                visible for the same reason a directly addressed one is.
                Ignored when ``visible_to_user_id`` is ``None``.
            hide_prompt: Filter and sort ``prompt`` as ``NULL``, for a caller
                who is not shown it, so a filter cannot read it back.

        Returns:
            The matching executions.
        """
        stmt = select(WorkflowExecution)
        stmt = self._scoped(stmt)
        if visible_to_user_id is not None:
            stmt = stmt.where(
                participant_clause(
                    visible_to_user_id, visible_to_group_ids, self._tenant_id
                )
            )
        columns = {"prompt": ColumnOverride(expression=null())} if hide_prompt else None
        stmt = apply_filters(
            stmt,
            WorkflowExecution,
            filters,
            readable=WorkflowExecution,
            columns=columns,
        )
        stmt = apply_sort(
            stmt,
            WorkflowExecution,
            sort,
            default=[col(WorkflowExecution.created_at).desc()],
            readable=WorkflowExecution,
            columns=columns,
        )
        result = await self._db.exec(stmt.limit(limit).offset(offset))
        return list(result.all())

    async def create(
        self,
        data: WorkflowExecutionCreate,
        *,
        workflow_id: str,
        user_id: str,
        is_draft: bool = False,
        tool_mocks: Sequence[dict[str, Any]] = (),
    ) -> WorkflowExecution:
        """Persist a new WorkflowExecution with audit fields populated.

        Args:
            data: The API-supplied snapshot of workflow and skill metadata.
            workflow_id: The workflow this run belongs to.
            user_id: The acting user, written to the audit columns.
            is_draft: Whether the workflow was still ``draft`` when the run
                started — a pre-publish test run. Server-set, like
                ``workflow_id``; recorded so ``repositories/metrics.py`` can
                exclude the run from the operations metrics.
            tool_mocks: Snapshot of the tool mocks this run should apply, taken
                at start time so later edits to the mock records cannot change
                how the run behaves. Server-set for the same reason as
                ``is_draft``, and only ever non-empty for a draft run.

        Returns:
            The persisted WorkflowExecution.
        """
        execution = WorkflowExecution.model_validate(
            {
                **data.model_dump(),
                "workflow_id": workflow_id,
                "is_draft": is_draft,
                "tool_mocks": list(tool_mocks),
                "tenant_id": self._require_tenant(),
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        self._db.add(execution)
        await commit_or_translate_user_fk(self._db, user_id=user_id)
        await self._db.refresh(execution)
        return execution

    async def next_tool_mock_ordinal(self, execution_id: str, key: str) -> int:
        """Increment and return the call count for one mocked tool of a run.

        The counter is what selects a mock's per-ordinal response, so it has to
        survive the process: an agent run spans many HTTP requests and may move
        between replicas. It is stored on the run rather than in memory for that
        reason, and committed immediately so the next call sees it.

        A run's branch sessions call tools in parallel, so the read-increment-
        write is serialized per run by an advisory lock (see
        :mod:`infrastructure.locks`); without it two calls could read the same
        count and both be handed the same ordinal.

        Args:
            execution_id: Primary key of the run whose counter to advance.
            key: ``"<server_id or 'builtin'>:<tool_name>"``, identifying the
                mocked tool within the run.

        Returns:
            The 1-based ordinal of this call.

        Raises:
            NotFoundError: If no execution exists with the given ID in this tenant.
        """
        self._require_tenant()
        async with advisory_lock(f"mock-ordinal:{execution_id}"):
            execution = await self._get_scoped(execution_id)
            if execution is None:
                raise NotFoundError("WorkflowExecution", execution_id)
            # Re-read under the lock: another session may have counted since
            # this database session last loaded the row.
            await self._db.refresh(execution)
            # Rebound rather than mutated in place: SQLAlchemy does not track
            # mutation of a plain JSON column's contents, so an in-place
            # increment would never be flushed.
            counts = dict(execution.tool_mock_calls)
            ordinal = counts.get(key, 0) + 1
            counts[key] = ordinal
            execution.tool_mock_calls = counts
            self._db.add(execution)
            await self._db.commit()
            return ordinal

    async def commit_shas_for_skill(self, agent_skill_id: str) -> set[str]:
        """Return every skill revision that executions of this skill are pinned to.

        These are the revisions a prune of the skill store must keep: each one
        is the code some WorkflowExecution started against and will keep loading
        on its next agent run. Rows predating the revisioned store have a NULL
        sha and contribute nothing.

        Args:
            agent_skill_id: Identifier of the skill whose executions to scan.

        Returns:
            The set of pinned commit shas.
        """
        stmt = select(WorkflowExecution.agent_skill_commit_sha).where(
            col(WorkflowExecution.agent_skill_id) == agent_skill_id,
            col(WorkflowExecution.agent_skill_commit_sha).is_not(None),
            WorkflowExecution.tenant_id == self._tenant_id,
        )
        result = await self._db.exec(stmt)
        return {sha for sha in result.all() if sha is not None}

    async def mark_finished(
        self,
        execution_id: str,
        *,
        status: WorkflowExecutionStatus,
        finished_at: datetime,
    ) -> None:
        """Stamp a run's terminal status and completion time.

        ``status`` and ``finished_at`` are server-managed, so they are written
        only here and never through the generic create/update path — the same
        arrangement as :meth:`repositories.workflow.SqlWorkflowRepository.mark_design_edited`.

        The write is idempotent: a run whose ``finished_at`` is already set is
        left untouched, so a later task write cannot move a recorded completion
        time. A missing (or cross-tenant) execution is a no-op rather than an
        error, because the caller is the best-effort completion evaluation that
        runs after every task write.

        Args:
            execution_id: Primary key of the execution to stamp.
            status: The terminal status to record.
            finished_at: The moment the run finished.
        """
        self._require_tenant()
        execution = await self._get_scoped(execution_id)
        if execution is None or execution.finished_at is not None:
            return
        execution.status = status
        execution.finished_at = finished_at
        self._db.add(execution)
        await self._db.commit()

    async def delete(self, execution_id: str) -> None:
        """Delete the WorkflowExecution with the given ID, raising NotFoundError if missing."""
        self._require_tenant()
        execution = await self._get_scoped(execution_id)
        if execution is None:
            raise NotFoundError("WorkflowExecution", execution_id)
        await self._db.delete(execution)
        await self._db.commit()
