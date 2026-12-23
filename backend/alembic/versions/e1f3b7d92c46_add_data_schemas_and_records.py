"""add data schemas and records

Revision ID: e1f3b7d92c46
Revises: c9d4f6a82e15
Create Date: 2026-12-23 20:45:00.000000

Adds ``data_schemas``, the registered shape of the data workflows collect, and
``data_records``, what each run collected. Task templates and tasks get the
schema they collect for and its fields, a task also when that was submitted.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1f3b7d92c46"
down_revision: str | Sequence[str] | None = "c9d4f6a82e15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
_TABLES = ("workflow_task_templates", "workflow_tasks")


def upgrade() -> None:
    """Upgrade schema: create both tables and extend tasks and task templates."""
    op.create_table(
        "data_schemas",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("updated_by", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("field_defs", _JSON, nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_data_schemas_tenant_id_name"),
    )
    op.create_table(
        "data_records",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("updated_by", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("data_schema_id", sa.String(), nullable=False),
        sa.Column("workflow_execution_id", sa.String(), nullable=False),
        sa.Column("data", _JSON, nullable=False),
        sa.Column("sources", _JSON, nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["data_schema_id"], ["data_schemas.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["workflow_execution_id"], ["workflow_executions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workflow_execution_id",
            "data_schema_id",
            name="uq_data_records_workflow_execution_id_data_schema_id",
        ),
    )
    op.create_index(
        "ix_data_records_data_schema_id_created_at",
        "data_records",
        ["data_schema_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_data_records_tenant_id"), "data_records", ["tenant_id"], unique=False
    )
    for table in _TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("data_schema_id", sa.String(), nullable=True))
            batch_op.add_column(
                sa.Column("data_field_keys", _JSON, nullable=False, server_default="[]")
            )
            batch_op.create_index(f"ix_{table}_data_schema_id", ["data_schema_id"])
            batch_op.create_foreign_key(
                f"fk_{table}_data_schema_id",
                "data_schemas",
                ["data_schema_id"],
                ["id"],
                ondelete="RESTRICT",
            )
    op.add_column(
        "workflow_tasks",
        sa.Column("data_submitted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema: undo both changes."""
    op.drop_column("workflow_tasks", "data_submitted_at")
    for table in _TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(f"fk_{table}_data_schema_id", type_="foreignkey")
            batch_op.drop_index(f"ix_{table}_data_schema_id")
            batch_op.drop_column("data_field_keys")
            batch_op.drop_column("data_schema_id")
    op.drop_table("data_records")
    op.drop_table("data_schemas")
