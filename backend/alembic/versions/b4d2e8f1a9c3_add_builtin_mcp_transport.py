"""add the builtin MCP transport

Revision ID: b4d2e8f1a9c3
Revises: ca6e55703967
Create Date: 2026-12-13 10:00:00.000000

Every tenant gets one ``mcp_servers`` row with the new ``builtin`` transport,
A2Flow's own tools (:mod:`infrastructure.builtin_mcp`). The rows themselves are
not inserted here: ``seed_builtin_mcp_servers`` adds them at startup for
existing tenants, and tenant creation adds one to each new tenant.

Only PostgreSQL needs a change: SQLite stores the enum as plain ``VARCHAR``
without a CHECK constraint, and ``builtin`` fits its length.

Code from before this revision cannot load a ``builtin`` row, so during a
rolling deploy a replica still on the old image fails to list MCP servers once
a new one has seeded them; finish the rollout before relying on MCP tools.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4d2e8f1a9c3"
down_revision: str | Sequence[str] | None = "ca6e55703967"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: add ``builtin`` to the ``mcptransport`` enum."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE mcptransport ADD VALUE IF NOT EXISTS 'builtin'")


#: Tables that point at an MCP server by a foreign key without cascading.
_REFERENCING = (
    "workflow_task_template_tool_bindings",
    "workflow_task_tool_bindings",
    "mcp_tool_mocks",
)

_BUILTIN_IDS = "SELECT id FROM mcp_servers WHERE transport = 'builtin'"


def downgrade() -> None:
    """Downgrade schema: delete the built-in server rows the old code cannot read.

    Refused while anything still binds or mocks one of their tools: those rows
    would otherwise be left pointing at nothing (SQLite does not enforce foreign
    keys during migrations). The enum value itself stays on PostgreSQL, which
    cannot drop one; unused, it is harmless.

    Raises:
        RuntimeError: If a task template, workflow task or tool mock still
            references a built-in server.
    """
    bind = op.get_bind()
    for table in _REFERENCING:
        count = bind.execute(
            sa.text(
                f"SELECT COUNT(*) FROM {table} WHERE mcp_server_id IN ({_BUILTIN_IDS})"
            )
        ).scalar_one()
        if count:
            raise RuntimeError(
                f"{count} row(s) of {table} still use the built-in A2Flow MCP "
                "server; remove them before downgrading"
            )
    op.execute(f"DELETE FROM mcp_server_tags WHERE resource_id IN ({_BUILTIN_IDS})")
    op.execute("DELETE FROM mcp_servers WHERE transport = 'builtin'")
