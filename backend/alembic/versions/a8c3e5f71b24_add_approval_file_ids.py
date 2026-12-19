"""add approval file ids

Revision ID: a8c3e5f71b24
Revises: f2b7c4e91a06
Create Date: 2026-12-18 10:00:00.000000

Adds ``approvals.file_ids``: the session files an approval asks a decision on.
Existing rows get an empty list.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8c3e5f71b24"
down_revision: str | Sequence[str] | None = "f2b7c4e91a06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: add ``approvals.file_ids``."""
    with op.batch_alter_table("approvals") as batch_op:
        batch_op.add_column(
            sa.Column(
                "file_ids",
                sa.JSON().with_variant(
                    postgresql.JSONB(astext_type=Text()), "postgresql"
                ),
                nullable=False,
                server_default="[]",
            )
        )


def downgrade() -> None:
    """Downgrade schema: drop ``approvals.file_ids``."""
    with op.batch_alter_table("approvals") as batch_op:
        batch_op.drop_column("file_ids")
