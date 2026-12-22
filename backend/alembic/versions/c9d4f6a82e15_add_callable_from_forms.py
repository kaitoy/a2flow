"""add callable_from_forms to tool bindings

Revision ID: c9d4f6a82e15
Revises: a8c3e5f71b24
Create Date: 2026-12-22 22:00:00.000000

Adds ``callable_from_forms`` to the tool bindings of tasks and task templates:
whether a form may call the tool while a person fills it in. Existing bindings
get ``false``.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9d4f6a82e15"
down_revision: str | Sequence[str] | None = "a8c3e5f71b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("workflow_task_tool_bindings", "workflow_task_template_tool_bindings")


def upgrade() -> None:
    """Upgrade schema: add ``callable_from_forms`` to both binding tables."""
    for table in _TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "callable_from_forms",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )


def downgrade() -> None:
    """Downgrade schema: drop ``callable_from_forms`` from both binding tables."""
    for table in _TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_column("callable_from_forms")
