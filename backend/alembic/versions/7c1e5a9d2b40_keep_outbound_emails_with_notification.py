"""keep an outbound email when its notification is deleted

Revision ID: 7c1e5a9d2b40
Revises: 3baf7438a170
Create Date: 2026-12-10 09:30:00.000000

``outbound_emails.notification_id`` cascaded deletes, so deleting a
notification also deleted the audit record of the mail announcing it, even a
sent or failed one. The foreign key now sets the column to NULL instead.

SQLite cannot alter a foreign key in place, hence ``batch_alter_table``, which
rebuilds the table there and issues plain ``ALTER TABLE`` statements on
PostgreSQL.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c1e5a9d2b40"
down_revision: str | Sequence[str] | None = "3baf7438a170"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK = "fk_outbound_emails_notification_id"


def _recreate_fk(ondelete: str) -> None:
    """Replace the notification foreign key with one using ``ondelete``."""
    with op.batch_alter_table("outbound_emails") as batch:
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.create_foreign_key(
            _FK, "notifications", ["notification_id"], ["id"], ondelete=ondelete
        )


def upgrade() -> None:
    """Upgrade schema: keep the email, clearing its notification link."""
    _recreate_fk("SET NULL")


def downgrade() -> None:
    """Downgrade schema: delete the email with its notification again."""
    _recreate_fk("CASCADE")
