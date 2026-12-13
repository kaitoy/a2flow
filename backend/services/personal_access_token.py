"""Use cases for personal access tokens: issuing, listing, revoking, authenticating.

Who may manage which tokens is an ownership rule, so it lives here rather than
in a role gate on the router:

* an ``admin`` (effective role, so a group grant counts) manages every token of
  the tenant and may issue one to any of its users except another admin -- a
  token acts as its owner, so that would let one admin act as another, which
  impersonation forbids too; only a ``super_admin`` may;
* anyone else sees and revokes only their own tokens, and may issue themselves
  one only while their tenant's ``allow_user_pats`` is on. Turning it off stops
  new self-issued tokens, not ones already issued.

Someone else's token reads as missing (404), like a cross-tenant id.

:func:`authenticate_personal_access_token` is the per-request half, called by
:func:`dependencies.auth.get_session_user` before any tenant is known.
"""

from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta

from infrastructure.auth_tokens import generate_token, hash_token
from models.personal_access_token import (
    PAT_DISPLAY_LENGTH,
    PAT_PREFIX,
    PersonalAccessToken,
    PersonalAccessTokenCreate,
    PersonalAccessTokenCreated,
    PersonalAccessTokenRead,
)
from models.user import Role, User, has_any_role
from repositories.effective_roles import EffectiveRoleRepository
from repositories.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from repositories.personal_access_token import PersonalAccessTokenRepository
from repositories.personal_access_token_auth import (
    SqlPersonalAccessTokenAuthRepository,
)
from repositories.query import FilterSpec, SortSpec
from repositories.tenant import TenantRepository
from repositories.user import UserRepository
from services.auth import account_active

#: The longest a token's stored ``last_used_at`` may lag behind its latest use,
#: so a client calling in a loop does not write the row on every request.
LAST_USED_INTERVAL = timedelta(minutes=1)


def _aware(dt: datetime) -> datetime:
    """Return ``dt`` with UTC attached when the database handed it back naive."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def authenticate_personal_access_token(
    repo: SqlPersonalAccessTokenAuthRepository, raw_token: str
) -> tuple[User, PersonalAccessToken]:
    """Resolve the user a raw token acts as.

    Args:
        repo: Looks the token up by its hash.
        raw_token: The value of the ``X-A2FLOW-ACCESS-TOKEN`` header.

    Returns:
        The token's owner and the token.

    Raises:
        UnauthorizedError: If no token matches, it has expired, or its owner is
            disabled or deleted or belongs to a disabled tenant.
    """
    found = await repo.get_with_user(hash_token(raw_token)) if raw_token else None
    if found is None:
        raise UnauthorizedError()
    token, user, tenant_enabled = found
    now = datetime.now(UTC)
    if token.expires_at is not None and _aware(token.expires_at) <= now:
        raise UnauthorizedError("Personal access token expired")
    if not account_active(user, bool(tenant_enabled)):
        raise UnauthorizedError()
    if token.last_used_at is None or now - _aware(token.last_used_at) > (
        LAST_USED_INTERVAL
    ):
        await repo.touch(token, now)
    return user, token


class PersonalAccessTokenService:
    """Issues, lists, and revokes personal access tokens."""

    def __init__(
        self,
        repo: PersonalAccessTokenRepository,
        users: UserRepository,
        tenants: TenantRepository,
        roles: EffectiveRoleRepository,
    ) -> None:
        """Initialize the service.

        Args:
            repo: Token persistence, scoped to the request's tenant.
            users: Resolves a token's owner.
            tenants: Reads the tenant's ``allow_user_pats`` setting.
            roles: Resolves the roles an owner inherits from their groups.
        """
        self._repo = repo
        self._users = users
        self._tenants = tenants
        self._roles = roles

    async def list(
        self,
        *,
        caller: User,
        caller_roles: Collection[str],
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[PersonalAccessTokenRead]:
        """Return the tokens the caller may see: all of the tenant's for an admin, else their own.

        Args:
            caller: The requesting user.
            caller_roles: The caller's effective roles.
            limit: Maximum number of records.
            offset: Number of records to skip.
            sort: Sort specifications; defaults to newest first.
            filters: Filter specifications, e.g. ``userId:eq:<id>``.

        Returns:
            The tokens, without their hashes.
        """
        owner_id = None if has_any_role(caller_roles, Role.admin) else caller.id
        tokens = await self._repo.list(
            owner_id=owner_id, limit=limit, offset=offset, sort=sort, filters=filters
        )
        return [PersonalAccessTokenRead.model_validate(t.model_dump()) for t in tokens]

    async def create(
        self,
        data: PersonalAccessTokenCreate,
        *,
        caller: User,
        caller_roles: Collection[str],
        tenant_id: str,
    ) -> PersonalAccessTokenCreated:
        """Issue a token and return it, raw, this once.

        Args:
            data: Owner, name, scopes, and expiry.
            caller: The requesting user.
            caller_roles: The caller's effective roles.
            tenant_id: The tenant the request acts in.

        Returns:
            The stored token plus the raw value, which is never shown again.

        Raises:
            NotFoundError: If the owner does not exist, is deleted, or is in
                another tenant.
            ForbiddenError: If a non-admin issues a token to someone else, or
                to themselves while their tenant does not allow it, or an
                admin who is not a ``super_admin`` issues one to another admin.
        """
        owner = await self._users.get(data.user_id)
        if (
            owner is None
            or owner.deleted_at is not None
            or owner.tenant_id != tenant_id
        ):
            raise NotFoundError("User", data.user_id)
        if owner.id != caller.id and Role.super_admin not in (caller.roles or []):
            # Judged on the owner's effective roles: an admin by group grant is
            # as privileged as one granted directly.
            inherited = await self._roles.group_roles_for_user(owner.id)
            if Role.admin in set(owner.roles or []) | inherited:
                raise ForbiddenError("Admins cannot issue tokens to other admins")
        if not has_any_role(caller_roles, Role.admin):
            if owner.id != caller.id:
                raise ForbiddenError("Only admins can issue tokens to other users")
            tenant = await self._tenants.get(tenant_id)
            if tenant is None or not tenant.allow_user_pats:
                raise ForbiddenError(
                    "Your tenant does not allow issuing personal access tokens"
                )
        raw = PAT_PREFIX + generate_token()
        token = await self._repo.create(
            data,
            token_hash=hash_token(raw),
            token_prefix=raw[:PAT_DISPLAY_LENGTH],
            user_id=caller.id,
        )
        return PersonalAccessTokenCreated.model_validate(
            {**token.model_dump(), "token": raw}
        )

    async def delete(
        self, token_id: str, *, caller: User, caller_roles: Collection[str]
    ) -> None:
        """Revoke a token.

        Args:
            token_id: The token to revoke.
            caller: The requesting user.
            caller_roles: The caller's effective roles.

        Raises:
            NotFoundError: If the token does not exist in this tenant, or a
                non-admin caller does not own it.
        """
        token = await self._repo.get(token_id)
        if token is None or (
            not has_any_role(caller_roles, Role.admin) and token.user_id != caller.id
        ):
            raise NotFoundError("PersonalAccessToken", token_id)
        await self._repo.delete(token)
