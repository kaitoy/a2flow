"""add saml sso, and the table that stops a SAML response being replayed

Revision ID: a9e4c2d7f1b3
Revises: f3b8d1c6a4e7
Create Date: 2026-12-07 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a9e4c2d7f1b3"
down_revision: str | Sequence[str] | None = "f3b8d1c6a4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROTOCOL = sa.Enum("oidc", "saml", name="ssoprotocol")
_RENAMES = [
    ("oidc_enabled", "sso_enabled"),
    ("oidc_groups_claim", "sso_groups_claim"),
    ("oidc_trust_email", "sso_trust_email"),
]


def upgrade() -> None:
    """Add SAML to tenant SSO, renaming the columns both protocols share."""
    # add_column does not emit CREATE TYPE on PostgreSQL; no-op on SQLite.
    _PROTOCOL.create(op.get_bind(), checkfirst=True)
    with op.batch_alter_table("tenants") as batch_op:
        for old, new in _RENAMES:
            batch_op.alter_column(old, new_column_name=new)
        batch_op.add_column(
            sa.Column("sso_protocol", _PROTOCOL, nullable=False, server_default="oidc")
        )
        batch_op.add_column(sa.Column("saml_idp_metadata", sa.String(), nullable=True))
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_tenant_id_oidc_subject")
        batch_op.alter_column("oidc_subject", new_column_name="sso_subject")
    # A batch resolves index columns against the table it started from, so the
    # index on the renamed column needs a batch of its own.
    with op.batch_alter_table("users") as batch_op:
        batch_op.create_index(
            "ix_users_tenant_id_sso_subject",
            ["tenant_id", "sso_subject"],
            unique=True,
            postgresql_where=sa.text("sso_subject IS NOT NULL"),
            sqlite_where=sa.text("sso_subject IS NOT NULL"),
        )
    op.create_table(
        "saml_used_requests",
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("request_id"),
    )


def downgrade() -> None:
    """Drop SAML and restore the OIDC column names."""
    op.drop_table("saml_used_requests")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_tenant_id_sso_subject")
        batch_op.alter_column("sso_subject", new_column_name="oidc_subject")
    # A batch resolves index columns against the table it started from, so the
    # index on the renamed column needs a batch of its own.
    with op.batch_alter_table("users") as batch_op:
        batch_op.create_index(
            "ix_users_tenant_id_oidc_subject",
            ["tenant_id", "oidc_subject"],
            unique=True,
            postgresql_where=sa.text("oidc_subject IS NOT NULL"),
            sqlite_where=sa.text("oidc_subject IS NOT NULL"),
        )
    with op.batch_alter_table("tenants") as batch_op:
        batch_op.drop_column("saml_idp_metadata")
        batch_op.drop_column("sso_protocol")
        for old, new in _RENAMES:
            batch_op.alter_column(new, new_column_name=old)
    _PROTOCOL.drop(op.get_bind(), checkfirst=True)
