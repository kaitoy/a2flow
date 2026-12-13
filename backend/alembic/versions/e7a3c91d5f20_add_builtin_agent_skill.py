"""add the built-in agent skill

Revision ID: e7a3c91d5f20
Revises: b4d2e8f1a9c3
Create Date: 2026-12-13 12:00:00.000000

Adds ``agent_skills.builtin``, which marks the one skill every tenant gets: a
general-purpose skill shipped with the backend (``backend/builtin_skills/``)
instead of cloned from a repository. The rows themselves are not inserted here:
``seed_builtin_agent_skills`` adds them at startup for existing tenants, and
tenant creation adds one to each new tenant.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a3c91d5f20"
down_revision: str | Sequence[str] | None = "b4d2e8f1a9c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BUILTIN_IDS = "SELECT id FROM agent_skills WHERE builtin"


def upgrade() -> None:
    """Upgrade schema: add ``agent_skills.builtin``."""
    with op.batch_alter_table("agent_skills") as batch_op:
        batch_op.add_column(
            sa.Column(
                "builtin", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )


def downgrade() -> None:
    """Downgrade schema: delete the built-in skill rows, then drop the column.

    The old code would read a built-in row as an ordinary skill with an empty
    repository URL and a revision directory that does not exist, so the rows go.
    Refused while a workflow still runs on one, which would be left pointing at
    nothing (SQLite does not enforce foreign keys during migrations).

    Raises:
        RuntimeError: If a workflow still references a built-in skill.
    """
    bind = op.get_bind()
    count = bind.execute(
        sa.text(
            f"SELECT COUNT(*) FROM workflows WHERE agent_skill_id IN ({_BUILTIN_IDS})"
        )
    ).scalar_one()
    if count:
        raise RuntimeError(
            f"{count} workflow(s) still use the built-in A2Flow skill; "
            "remove them before downgrading"
        )
    op.execute(f"DELETE FROM agent_skill_tags WHERE resource_id IN ({_BUILTIN_IDS})")
    op.execute("DELETE FROM agent_skills WHERE builtin")
    with op.batch_alter_table("agent_skills") as batch_op:
        batch_op.drop_column("builtin")
