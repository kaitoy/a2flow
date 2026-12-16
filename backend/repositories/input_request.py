"""InputRequest repository: Protocol interface and SQLModel-backed implementation.

Who a request is addressed to is one SQL rule, :func:`addressed_to`, shared by
this repository and by ``SqlWorkflowExecutionRepository.list``. Raw group
membership is deliberately enough, unlike for an approval
(:class:`services.approver_groups.ApproverGroupResolver`): answering takes no
role, so there is no role half for a caller to apply first.

Authorization is the caller's job: services fetch the run through the
access-tag-scoped execution repository first, so this repository carries no
visibility clause of its own.
"""

from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import ColumnElement, or_
from sqlmodel import col, select, update

from models.execution_session import ExecutionSession
from models.input_request import InputRequest, InputRequestCreate, InputRequestStatus
from models.user_group import UserGroupMember
from repositories._integrity import commit_or_translate_user_fk
from repositories._scoped import TenantScopedRepository


def addressed_to(user_id: str) -> ColumnElement[bool]:
    """Return the condition matching the requests ``user_id`` may answer.

    Args:
        user_id: The user to match.

    Returns:
        A predicate on :class:`~models.input_request.InputRequest`: it names
        the user, or a group they belong to.
    """
    return or_(
        col(InputRequest.assignee) == user_id,
        col(InputRequest.assignee_group_id).in_(
            select(UserGroupMember.group_id).where(
                col(UserGroupMember.user_id) == user_id
            )
        ),
    )


class InputRequestRepository(Protocol):
    """Interface for InputRequest persistence operations."""

    async def create(
        self, data: InputRequestCreate, *, user_id: str
    ) -> InputRequest | None: ...

    async def list_for_execution(self, execution_id: str) -> list[InputRequest]: ...

    async def pending_for_session(self, session_id: str) -> InputRequest | None: ...

    async def exists_for_recipient(self, execution_id: str, user_id: str) -> bool: ...

    async def may_answer(self, request_id: str, user_id: str) -> bool: ...

    async def link(
        self, request_id: str, tool_call_id: str, *, user_id: str
    ) -> None: ...

    async def cancel_pending(self, session_id: str, *, user_id: str) -> None: ...

    async def close(
        self, request_id: str, *, status: InputRequestStatus, user_id: str
    ) -> bool: ...


class SqlInputRequestRepository(TenantScopedRepository[InputRequest]):
    """SQLModel-backed implementation of :class:`InputRequestRepository`."""

    model = InputRequest

    async def create(
        self, data: InputRequestCreate, *, user_id: str
    ) -> InputRequest | None:
        """Record a request, unless the session already has one pending.

        A session waits on one form at a time, so it has at most one pending
        request. The first stands: whoever it asked is already notified.

        ADK runs the calls of one model response concurrently, so two may land
        here at once. They take turns on a write that changes nothing: it locks
        the session's row on PostgreSQL and the whole database on SQLite, where
        ``FOR UPDATE`` does nothing -- either held until the commit below.

        Args:
            data: The request.
            user_id: The acting user, recorded in the audit fields.

        Returns:
            The stored row, ``pending``; ``None`` when the session's earlier
            request is still open (:meth:`pending_for_session`).
        """
        await self._db.exec(
            update(ExecutionSession)
            .where(col(ExecutionSession.id) == data.session_id)
            .values(updated_at=ExecutionSession.updated_at)
        )
        if await self.pending_for_session(data.session_id) is not None:
            return None
        row = InputRequest.model_validate(
            {
                **data.model_dump(),
                "tenant_id": self._require_tenant(),
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        self._db.add(row)
        await commit_or_translate_user_fk(self._db, user_id=user_id)
        await self._db.refresh(row)
        return row

    async def list_for_execution(self, execution_id: str) -> list[InputRequest]:
        """Return every request of a run, oldest first."""
        stmt = self._scoped(
            select(InputRequest).where(
                col(InputRequest.workflow_execution_id) == execution_id
            )
        ).order_by(col(InputRequest.created_at), col(InputRequest.id))
        return list((await self._db.exec(stmt)).all())

    async def pending_for_session(self, session_id: str) -> InputRequest | None:
        """Return the session's open request, or ``None``."""
        stmt = self._scoped(
            select(InputRequest).where(
                col(InputRequest.session_id) == session_id,
                col(InputRequest.status) == InputRequestStatus.pending,
            )
        ).execution_options(populate_existing=True)
        return (await self._db.exec(stmt)).first()

    async def exists_for_recipient(self, execution_id: str, user_id: str) -> bool:
        """Return whether a run ever asked ``user_id`` for input.

        Backs read access to the run's shared chat, whatever became of the
        request -- like an approver's access, which outlives their decision.

        Args:
            execution_id: Identifier of the run.
            user_id: The candidate recipient.

        Returns:
            ``True`` if any request of the run is addressed to them, directly
            or through a group.
        """
        stmt = self._scoped(
            select(InputRequest).where(
                col(InputRequest.workflow_execution_id) == execution_id,
                addressed_to(user_id),
            )
        ).limit(1)
        return (await self._db.exec(stmt)).first() is not None

    async def may_answer(self, request_id: str, user_id: str) -> bool:
        """Return whether a request is addressed to ``user_id``.

        Group membership is read now, not when the request was made, so it
        follows the group.

        Args:
            request_id: Identifier of the request.
            user_id: The person answering.

        Returns:
            ``True`` if they may answer it.
        """
        stmt = self._scoped(
            select(InputRequest).where(
                col(InputRequest.id) == request_id, addressed_to(user_id)
            )
        )
        return (await self._db.exec(stmt)).first() is not None

    async def link(self, request_id: str, tool_call_id: str, *, user_id: str) -> None:
        """Record the form call that answers a request."""
        await self._update(
            col(InputRequest.id) == request_id,
            user_id=user_id,
            tool_call_id=tool_call_id,
        )
        await self._db.commit()

    async def cancel_pending(self, session_id: str, *, user_id: str) -> None:
        """Close whatever request a session has open, as ``cancelled``."""
        await self._update(
            col(InputRequest.session_id) == session_id,
            col(InputRequest.status) == InputRequestStatus.pending,
            user_id=user_id,
            status=InputRequestStatus.cancelled,
        )
        await self._db.commit()

    async def close(
        self, request_id: str, *, status: InputRequestStatus, user_id: str
    ) -> bool:
        """Record a person's answer or refusal, if the request is still open.

        A compare-and-set: two members of the group asked may answer at once,
        and only the first counts.

        Leaves the commit to the caller, who commits it together with handing
        the session the answer (:func:`services.session_queue.resume_waiting`):
        a request closed on its own would leave the session waiting for an
        answer nobody can give any more.

        Args:
            request_id: Identifier of the request.
            status: ``answered`` or ``declined``.
            user_id: Who answered.

        Returns:
            ``True`` when this call closed it; ``False`` when it had already
            left ``pending``.
        """
        return await self._update(
            col(InputRequest.id) == request_id,
            col(InputRequest.status) == InputRequestStatus.pending,
            user_id=user_id,
            status=status,
            answered_by=user_id,
            answered_at=datetime.now(UTC),
        )

    async def _update(
        self, *where: ColumnElement[bool], user_id: str, **values: Any
    ) -> bool:
        """Write ``values`` to the tenant's matching rows, without committing.

        Returns:
            ``True`` when any row matched.
        """
        result = await self._db.exec(
            update(InputRequest)
            .where(col(InputRequest.tenant_id) == self._require_tenant(), *where)
            .values(**values, updated_by=user_id)
        )
        return bool(result.rowcount)
