"""run design sessions on the server

Revision ID: d5f1a8c2e730
Revises: e7a3c91d5f20
Create Date: 2026-12-14 12:00:00.000000

A workflow's design session gets an ``execution_sessions`` row (``kind``
``design``), so the session runner queues and runs its turns the way it runs a
workflow execution's. Such a row belongs to a workflow, not a run:
``workflow_execution_id`` becomes nullable, ``workflow_id`` is added, and
``ck_execution_sessions_owner`` requires exactly one of the two.

No rows are inserted: a design session's row is created when it is first given
input.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlmodel.sql.sqltypes import AutoString

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5f1a8c2e730"
down_revision: str | Sequence[str] | None = "e7a3c91d5f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: let ``execution_sessions`` hold design sessions."""
    if op.get_bind().dialect.name == "postgresql":
        # Committed on its own: PostgreSQL refuses a new enum value inside
        # the transaction that goes on to use it.
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TYPE executionsessionkind ADD VALUE IF NOT EXISTS 'design'"
            )
    with op.batch_alter_table("execution_sessions") as batch_op:
        batch_op.alter_column(
            "workflow_execution_id",
            existing_type=AutoString(),
            nullable=True,
        )
        batch_op.add_column(sa.Column("workflow_id", AutoString(), nullable=True))
        batch_op.create_foreign_key(
            "fk_execution_sessions_workflow_id",
            "workflows",
            ["workflow_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_execution_sessions_workflow_id", ["workflow_id"])
        batch_op.create_check_constraint(
            "ck_execution_sessions_owner",
            "(workflow_execution_id IS NULL) <> (workflow_id IS NULL)",
        )


def downgrade() -> None:
    """Downgrade schema: drop the design sessions, then their columns.

    The ``design`` enum value stays on PostgreSQL, which cannot drop one;
    unused, it is harmless.
    """
    op.execute(
        "DELETE FROM session_stream_events WHERE session_id IN "
        "(SELECT id FROM execution_sessions WHERE workflow_id IS NOT NULL)"
    )
    op.execute("DELETE FROM execution_sessions WHERE workflow_id IS NOT NULL")
    with op.batch_alter_table("execution_sessions") as batch_op:
        batch_op.drop_constraint("ck_execution_sessions_owner", type_="check")
        batch_op.drop_index("ix_execution_sessions_workflow_id")
        batch_op.drop_constraint(
            "fk_execution_sessions_workflow_id", type_="foreignkey"
        )
        batch_op.drop_column("workflow_id")
        batch_op.alter_column(
            "workflow_execution_id",
            existing_type=AutoString(),
            nullable=False,
        )
