"""add knowledge conversions per tenant

Revision ID: e5a9c3f7b1d2
Revises: d2e8f6a1b9c4
Create Date: 2026-11-28 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5a9c3f7b1d2"
down_revision: str | Sequence[str] | None = "d2e8f6a1b9c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add how many knowledge documents one tenant may convert at once."""
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "knowledge_conversions_per_tenant",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )


def downgrade() -> None:
    """Drop the per-tenant conversion limit."""
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.drop_column("knowledge_conversions_per_tenant")
