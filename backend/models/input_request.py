"""InputRequest model: an input form a run addressed to someone other than its initiator.

The forms an agent renders (``render_a2ui``) are its run's initiator's to fill
in. When someone else knows the answer, the agent calls ``request_input``
first (:mod:`infrastructure.input_request_tools`): that records an
:class:`InputRequest` naming **one destination** -- a user, or a
:class:`~models.user_group.UserGroup` any member of which may answer -- and
notifies them. The form the agent then renders belongs to that request, and
only its destination may submit it.

**The server pairs the form with the request, not the model.** Rendering a form
ends the turn, so when the turn settles
(:func:`services.session_settle.settle_turn`) the session's pending request and
the form left open are each other's: ``tool_call_id`` records it. A request
left without a form -- the agent never drew one, or the turn failed -- is
``cancelled`` then. So between turns a session has a pending request exactly
when it is ``waiting_for_answer``.

Being asked opens the run's shared chat to the destination, read-only, like an
approval does for its approver; unlike an approval it takes no role, and
authorizes nothing. The answer itself is not stored here: it is the form call's
result, in the session's history.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import field_serializer, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.base import BaseEntity, TZDateTime, iso_z_or_none
from models.constraints import BodyText, ShortText
from models.tenant_scoped import TenantScoped

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)


class InputRequestStatus(StrEnum):
    """Where a request stands, declared in sort order; only ``pending`` is open."""

    pending = "pending"
    """Waiting for its destination to answer."""

    answered = "answered"
    """The form was submitted."""

    declined = "declined"
    """Someone it was addressed to said they cannot answer, and why."""

    cancelled = "cancelled"
    """Withdrawn unanswered: no form was shown for it, or its turn failed."""


class InputRequestCreate(SQLModel):
    """What is recorded when an agent asks someone for input."""

    model_config = _alias_config

    workflow_execution_id: str
    """Identifier of the WorkflowExecution asking."""

    session_id: str
    """The ADK session (the chat) the form is shown in. Not a foreign key:
    sessions go with their run, which already cascades here."""

    title: ShortText
    """Short headline of what is asked."""

    description: BodyText | None = None
    """Longer explanation, sent with the notification."""

    assignee: str | None = None
    """Id of the one user asked; mutually exclusive with ``assignee_group_id``."""

    assignee_group_id: str | None = None
    """Id of the user group asked, any member of which may answer."""

    @model_validator(mode="after")
    def _one_destination(self) -> "InputRequestCreate":
        """Reject a request naming both a user and a group, or neither."""
        if (self.assignee is None) == (self.assignee_group_id is None):
            raise ValueError("name exactly one of assignee and assigneeGroupId")
        return self


class InputRequest(InputRequestCreate, TenantScoped, BaseEntity, table=True):
    """Database-persisted request for input.

    ``status``, ``answered_by`` and ``answered_at`` are written once, when the
    request leaves :attr:`InputRequestStatus.pending`
    (:meth:`repositories.input_request.SqlInputRequestRepository.close`).
    """

    __tablename__ = "input_requests"

    status: InputRequestStatus = InputRequestStatus.pending
    tool_call_id: str | None = None
    """The ``render_a2ui`` call whose form answers the request; ``None`` while
    the turn that asked is still running."""

    answered_by: str | None = None
    """Id of the user who answered or declined."""

    answered_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When they did."""

    __table_args__ = (
        Index("ix_input_requests_workflow_execution_id", "workflow_execution_id"),
        Index("ix_input_requests_session_id", "session_id"),
        Index("ix_input_requests_assignee", "assignee"),
        Index("ix_input_requests_assignee_group_id", "assignee_group_id"),
        ForeignKeyConstraint(
            ["workflow_execution_id"],
            ["workflow_executions.id"],
            ondelete="CASCADE",
            name="fk_input_requests_workflow_execution_id",
        ),
        ForeignKeyConstraint(
            ["assignee"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_input_requests_assignee",
        ),
        ForeignKeyConstraint(
            ["assignee_group_id"],
            ["user_groups.id"],
            ondelete="RESTRICT",
            name="fk_input_requests_assignee_group_id",
        ),
        ForeignKeyConstraint(
            ["answered_by"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_input_requests_answered_by",
        ),
        CheckConstraint(
            "(assignee IS NULL) <> (assignee_group_id IS NULL)",
            name="ck_input_requests_single_destination",
        ),
    )

    @field_serializer("answered_at", when_used="json")
    def _serialize_answered_at(self, dt: datetime | None) -> str | None:
        """Serialize ``answered_at`` as ISO-8601 with a ``Z`` suffix, or ``None``."""
        return iso_z_or_none(dt)
