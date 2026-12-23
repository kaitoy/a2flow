"""add started_at to workflow tasks

Revision ID: f4a8d2c61b37
Revises: e1f3b7d92c46
Create Date: 2026-12-23 22:00:00.000000

When a task last became ``in_progress``, so that a value is only collected from
the tool calls made for it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f4a8d2c61b37"
down_revision: str | Sequence[str] | None = "e1f3b7d92c46"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: add ``workflow_tasks.started_at``."""
    op.add_column(
        "workflow_tasks",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema: drop it again."""
    op.drop_column("workflow_tasks", "started_at")
