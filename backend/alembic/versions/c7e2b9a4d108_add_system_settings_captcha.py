"""add CAPTCHA settings to system_settings

Revision ID: c7e2b9a4d108
Revises: f4a8d2c61b37
Create Date: 2026-12-27 14:25:00.000000

Adds the six opt-in sign-up CAPTCHA columns to ``system_settings``, defaulting
``captcha_provider`` to ``none`` so existing deployments remain unchanged until
an operator enables a provider.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlmodel.sql.sqltypes import AutoString

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7e2b9a4d108"
down_revision: str | Sequence[str] | None = "f4a8d2c61b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CAPTCHA_PROVIDER_ENUM = sa.Enum(
    "none",
    "turnstile",
    "hcaptcha",
    "recaptcha_enterprise",
    name="captchaprovider",
)
_RECAPTCHA_MODE_ENUM = sa.Enum(
    "checkbox",
    "score",
    name="recaptchamode",
)


def upgrade() -> None:
    """Upgrade schema: add CAPTCHA columns to ``system_settings``."""
    bind = op.get_bind()
    _CAPTCHA_PROVIDER_ENUM.create(bind, checkfirst=True)
    _RECAPTCHA_MODE_ENUM.create(bind, checkfirst=True)
    op.add_column(
        "system_settings",
        sa.Column(
            "captcha_provider",
            _CAPTCHA_PROVIDER_ENUM,
            nullable=False,
            server_default="none",
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column("captcha_site_key", AutoString(), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column("captcha_secret_key", AutoString(), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column("captcha_project_id", AutoString(), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "captcha_recaptcha_mode",
            _RECAPTCHA_MODE_ENUM,
            nullable=False,
            server_default="checkbox",
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "captcha_min_score",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.5"),
        ),
    )


def downgrade() -> None:
    """Downgrade schema: drop CAPTCHA columns and enum types."""
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.drop_column("captcha_min_score")
        batch_op.drop_column("captcha_recaptcha_mode")
        batch_op.drop_column("captcha_project_id")
        batch_op.drop_column("captcha_secret_key")
        batch_op.drop_column("captcha_site_key")
        batch_op.drop_column("captcha_provider")
    bind = op.get_bind()
    _RECAPTCHA_MODE_ENUM.drop(bind, checkfirst=True)
    _CAPTCHA_PROVIDER_ENUM.drop(bind, checkfirst=True)
