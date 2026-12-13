"""Tenant-unscoped lookup of a personal access token by its hash.

One of the audited tenant-unscoped query modules (see "Tenant Scoping in the
Repository Layer" in ``.claude/rules/backend-patterns.md``). Authenticating a
request is what establishes its user, and so its tenant: when a token arrives,
nothing is known yet but the token itself, so the lookup cannot be scoped to a
tenant. It is safe unscoped because the hash is of a 256-bit random value --
knowing it already is the credential -- and it returns only the one row it
matches, together with the owner that row names.
"""

from datetime import datetime

from sqlmodel import col, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from models.personal_access_token import PersonalAccessToken
from models.tenant import Tenant
from models.user import User


class SqlPersonalAccessTokenAuthRepository:
    """Finds a token and its owner by hash, and records its use."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the repository.

        Args:
            session: The request-scoped async database session.
        """
        self._db = session

    async def get_with_user(
        self, token_hash: str
    ) -> tuple[PersonalAccessToken, User, bool | None] | None:
        """Return a token, its owner, and the owner's tenant flag in one query.

        Args:
            token_hash: SHA-256 hash of the presented token.

        Returns:
            ``(token, user, tenant_enabled)``, or ``None`` if no token matches.
        """
        stmt = (
            select(PersonalAccessToken, User, Tenant.enabled)
            .join(User, col(User.id) == PersonalAccessToken.user_id)
            .outerjoin(Tenant, col(Tenant.id) == User.tenant_id)
            .where(col(PersonalAccessToken.token_hash) == token_hash)
        )
        row = (await self._db.exec(stmt)).first()
        return None if row is None else (row[0], row[1], row[2])

    async def touch(self, token: PersonalAccessToken, now: datetime) -> None:
        """Record ``now`` as the token's last use.

        Writes ``updated_at`` back unchanged: using a token is not editing it,
        and the column's ``onupdate`` would otherwise move it.

        Args:
            token: The token that was just used.
            now: The time of use.
        """
        await self._db.exec(
            update(PersonalAccessToken)
            .where(col(PersonalAccessToken.id) == token.id)
            .values(last_used_at=now, updated_at=token.updated_at)
        )
        await self._db.commit()
