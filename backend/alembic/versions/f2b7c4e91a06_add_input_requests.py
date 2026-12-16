"""add input requests

Revision ID: f2b7c4e91a06
Revises: d5f1a8c2e730
Create Date: 2026-12-15 18:00:00.000000

Adds ``input_requests`` (an input form a run addressed to a user or a group),
the ``waiting_for_answer`` session status a session holds while one is open, and
the ``input_request`` notification type. SQLite stores both enums as plain
``VARCHAR`` without a CHECK constraint, so only PostgreSQL needs the new values.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlmodel.sql.sqltypes import AutoString

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2b7c4e91a06"
down_revision: str | Sequence[str] | None = "d5f1a8c2e730"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: add ``input_requests`` and the two enum values."""
    if op.get_bind().dialect.name == "postgresql":
        # Committed on its own: PostgreSQL refuses a new enum value inside
        # the transaction that goes on to use it.
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TYPE executionsessionstatus "
                "ADD VALUE IF NOT EXISTS 'waiting_for_answer' "
                "AFTER 'waiting_for_approval'"
            )
            op.execute(
                "ALTER TYPE notificationtype ADD VALUE IF NOT EXISTS 'input_request'"
            )
    op.create_table(
        "input_requests",
        sa.Column("id", AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", AutoString(), nullable=False),
        sa.Column("updated_by", AutoString(), nullable=False),
        sa.Column("tenant_id", AutoString(), nullable=False),
        sa.Column("workflow_execution_id", AutoString(), nullable=False),
        sa.Column("session_id", AutoString(), nullable=False),
        sa.Column("title", AutoString(), nullable=False),
        sa.Column("description", AutoString(), nullable=True),
        sa.Column("assignee", AutoString(), nullable=True),
        sa.Column("assignee_group_id", AutoString(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "answered",
                "declined",
                "cancelled",
                name="inputrequeststatus",
            ),
            nullable=False,
        ),
        sa.Column("tool_call_id", AutoString(), nullable=True),
        sa.Column("answered_by", AutoString(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["workflow_execution_id"],
            ["workflow_executions.id"],
            name="fk_input_requests_workflow_execution_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["assignee"],
            ["users.id"],
            name="fk_input_requests_assignee",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assignee_group_id"],
            ["user_groups.id"],
            name="fk_input_requests_assignee_group_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["answered_by"],
            ["users.id"],
            name="fk_input_requests_answered_by",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(assignee IS NULL) <> (assignee_group_id IS NULL)",
            name="ck_input_requests_single_destination",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "tenant_id",
        "workflow_execution_id",
        "session_id",
        "assignee",
        "assignee_group_id",
    ):
        op.create_index(f"ix_input_requests_{column}", "input_requests", [column])


def downgrade() -> None:
    """Downgrade schema: drop the requests and what the old code cannot read.

    A session waiting on an answer goes back to ``waiting_for_input``, so its
    form is the initiator's to fill in. The two enum values stay on PostgreSQL,
    which cannot drop one; unused, they are harmless.
    """
    op.execute(
        "UPDATE outbound_emails SET notification_id = NULL WHERE notification_id IN "
        "(SELECT id FROM notifications WHERE type = 'input_request')"
    )
    op.execute("DELETE FROM notifications WHERE type = 'input_request'")
    op.execute(
        "UPDATE execution_sessions SET status = 'waiting_for_input' "
        "WHERE status = 'waiting_for_answer'"
    )
    op.drop_table("input_requests")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TYPE inputrequeststatus")
