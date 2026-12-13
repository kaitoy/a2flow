"""Personal access token repository: the tenant-scoped management half.

Issuing, listing, and revoking tokens. The per-request lookup by token hash
lives in :mod:`repositories.personal_access_token_auth` instead, because it runs
before the caller's tenant is known.
"""

from collections.abc import Sequence
from typing import Protocol

from sqlmodel import col, select

from models.personal_access_token import (
    PersonalAccessToken,
    PersonalAccessTokenCreate,
    PersonalAccessTokenRead,
)
from repositories._integrity import commit_or_translate_user_fk
from repositories._scoped import TenantScopedRepository
from repositories.query import FilterSpec, SortSpec, apply_filters, apply_sort


class PersonalAccessTokenRepository(Protocol):
    """Interface for personal access token persistence."""

    async def get(self, token_id: str) -> PersonalAccessToken | None: ...

    async def list(
        self,
        *,
        owner_id: str | None,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[PersonalAccessToken]: ...

    async def create(
        self,
        data: PersonalAccessTokenCreate,
        *,
        token_hash: str,
        token_prefix: str,
        user_id: str,
    ) -> PersonalAccessToken: ...

    async def delete(self, token: PersonalAccessToken) -> None: ...


class SqlPersonalAccessTokenRepository(TenantScopedRepository[PersonalAccessToken]):
    """SQLModel-backed implementation of :class:`PersonalAccessTokenRepository`."""

    model = PersonalAccessToken

    async def get(self, token_id: str) -> PersonalAccessToken | None:
        """Return the token with the given id in this tenant, or ``None``."""
        return await self._get_scoped(token_id)

    async def list(
        self,
        *,
        owner_id: str | None,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[PersonalAccessToken]:
        """Return the tenant's tokens, newest first by default.

        Args:
            owner_id: Only this user's tokens, or ``None`` for every token in
                the tenant. Applied before ``filters``, which can only narrow.
            limit: Maximum number of records.
            offset: Number of records to skip.
            sort: Sort specifications; defaults to ``created_at`` descending.
            filters: Filter specifications applied as a conjunction.

        Returns:
            The matching tokens.
        """
        stmt = self._scoped(select(PersonalAccessToken))
        if owner_id is not None:
            stmt = stmt.where(PersonalAccessToken.user_id == owner_id)
        stmt = apply_filters(
            stmt, PersonalAccessToken, filters, readable=PersonalAccessTokenRead
        )
        stmt = apply_sort(
            stmt,
            PersonalAccessToken,
            sort,
            default=[col(PersonalAccessToken.created_at).desc()],
            readable=PersonalAccessTokenRead,
        )
        result = await self._db.exec(stmt.limit(limit).offset(offset))
        return list(result.all())

    async def create(
        self,
        data: PersonalAccessTokenCreate,
        *,
        token_hash: str,
        token_prefix: str,
        user_id: str,
    ) -> PersonalAccessToken:
        """Store a new token by its hash.

        Args:
            data: The token's owner, name, scopes, and expiry.
            token_hash: SHA-256 of the raw token.
            token_prefix: The raw token's leading characters, for display.
            user_id: The acting user, recorded in the audit fields.

        Returns:
            The stored token.
        """
        token = PersonalAccessToken.model_validate(
            {
                **data.model_dump(),
                "tenant_id": self._require_tenant(),
                "token_hash": token_hash,
                "token_prefix": token_prefix,
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        self._db.add(token)
        await commit_or_translate_user_fk(self._db, user_id=user_id)
        await self._db.refresh(token)
        return token

    async def delete(self, token: PersonalAccessToken) -> None:
        """Delete (revoke) a token the caller already fetched through :meth:`get`.

        Args:
            token: The token to delete.
        """
        await self._db.delete(token)
        await self._db.commit()
