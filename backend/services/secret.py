"""Use case service for Secret resources.

Wraps the :class:`SecretRepository` with the three business rules the routers
need: plaintext entry values are encrypted with the owning tenant's data key
before they reach the repository (so the persistence layer never sees them), and partial updates are validated
against the *merged* per-type shape — ``SecretCreate``'s validator covers POST
bodies, but only the service can combine a PATCH body with the stored record.

The third rule is that only an ``admin`` (or ``super_admin``) may create, edit,
retag, or delete a ``vault`` secret, even though secret writes as a whole are
open to ``developer`` too. A vault secret stores no value, only a KV v2 path,
and it is read with the tenant's own Vault credential: whoever may choose the
path may read anything that credential can, so a developer able to point a
secret of their own at the path behind one an access-control tag hides from
them would read it straight through the tag. Every field of a vault secret
counts, not just the path, the same way ``TagService`` treats an
access-control tag.

Listing a secret's entry keys is delegated to
:class:`~infrastructure.secret_resolver.SecretResolver`, the one component that
already knows how to reach both storage backends, so the "can this Vault path
be read" guards are not restated here.
"""

from collections.abc import Collection, Sequence

from infrastructure.secret_cipher import SecretCipher
from infrastructure.secret_resolver import SecretResolver
from infrastructure.tenant_cipher import TenantCiphers
from models.secret import Secret, SecretCreate, SecretRead, SecretType, SecretUpdate
from models.user import Role, has_any_role
from repositories.exceptions import (
    ForbiddenError,
    NotFoundError,
    SecretValidationError,
)
from repositories.query import FilterSpec, SortSpec
from repositories.secret import SecretRepository

#: Alias for ``list[SecretRead]``: the ``list`` method below shadows the
#: builtin inside the service class body.
_ReadList = list[SecretRead]

#: The Vault reference fields that must all be present on a ``vault`` secret
#: and all be absent on a ``local`` one.
_VAULT_FIELDS = ("vault_mount", "vault_path")


class SecretService:
    """Application service orchestrating Secret operations."""

    def __init__(
        self,
        repo: SecretRepository,
        ciphers: TenantCiphers,
        resolver: SecretResolver,
        *,
        tenant_id: str | None,
    ) -> None:
        """Initialize the service.

        Args:
            repo: Repository providing Secret persistence.
            ciphers: Source of the tenant data-key cipher local secret values
                are encrypted with before storage.
            resolver: Resolver used to enumerate a secret's entry keys, which
                for a ``vault`` secret means a live read of its KV v2 path.
            tenant_id: The tenant ``repo`` is scoped to, whose data key a new
                secret is encrypted with; ``None`` only in the read-only
                all-tenants scope, which never creates anything.
        """
        self._repo = repo
        self._ciphers = ciphers
        self._resolver = resolver
        self._tenant_id = tenant_id

    async def get(self, secret_id: str) -> Secret:
        """Return the Secret with the given ID.

        Args:
            secret_id: Identifier of the secret to fetch.

        Returns:
            The matching Secret.

        Raises:
            NotFoundError: If no secret exists with the given ID.
        """
        secret = await self._repo.get(secret_id)
        if secret is None:
            raise NotFoundError("Secret", secret_id)
        return secret

    async def list_keys(self, secret_id: str) -> list[str]:
        """Return the entry keys of one Secret, exposing no value.

        Args:
            secret_id: Identifier of the secret whose keys are wanted.

        Returns:
            The entry keys in sorted order.

        Raises:
            NotFoundError: If no secret exists with the given ID.
            SecretResolutionError: If the secret is ``vault``-typed and its
                path cannot be read.
        """
        return await self._resolver.list_keys(await self.get(secret_id))

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        tag_ids: Sequence[str] = (),
    ) -> list[Secret]:
        """Return a page of Secret records.

        Args:
            limit: Maximum number of records to return.
            offset: Number of records to skip.
            sort: Ordering instructions applied to the query.
            filters: Field filters applied to the query.
            tag_ids: Narrows the page to secrets carrying every listed tag.

        Returns:
            The requested page of secrets.
        """
        return await self._repo.list(
            limit=limit, offset=offset, sort=sort, filters=filters, tag_ids=tag_ids
        )

    async def to_read(self, secret: Secret) -> SecretRead:
        """Project one Secret into its API read view, attaching its tags.

        Args:
            secret: The persisted secret to project.

        Returns:
            The read view, with values dropped and tag ids attached.
        """
        return SecretRead.from_secret(
            secret, tag_ids=await self._repo.tag_ids_for(secret.id)
        )

    async def to_read_many(self, secrets: Sequence[Secret]) -> _ReadList:
        """Project a page of Secrets into read views, reading their tags in one query.

        Args:
            secrets: The persisted secrets to project.

        Returns:
            The read views, in the order they were given.
        """
        by_id = await self._repo.tag_ids_for_many([s.id for s in secrets])
        return [SecretRead.from_secret(s, tag_ids=by_id.get(s.id, [])) for s in secrets]

    @staticmethod
    def _assert_may_write_vault_secret(caller_roles: Collection[str]) -> None:
        """Refuse a write to a ``vault`` secret by anyone but an admin.

        Args:
            caller_roles: The caller's effective roles, including any inherited
                through a user group.

        Raises:
            ForbiddenError: If the caller is neither ``admin`` nor ``super_admin``.
        """
        if not has_any_role(caller_roles, Role.admin):
            raise ForbiddenError(
                "Only an admin may create, edit, or delete a Vault secret"
            )

    async def set_tags(
        self,
        secret_id: str,
        tag_ids: Sequence[str],
        *,
        caller_roles: Collection[str],
    ) -> Secret:
        """Replace a Secret's tag attachments wholesale.

        Args:
            secret_id: Identifier of the secret to retag.
            tag_ids: Ids of the tags it should carry.
            caller_roles: The caller's effective roles, checked only when the
                secret is a ``vault`` one.

        Returns:
            The secret, unchanged apart from its attachments.

        Raises:
            NotFoundError: If no secret exists with the given ID.
            ForbiddenError: If the secret is a ``vault`` one and the caller is
                not an admin.
            ForeignKeyViolationError: If any id does not name a tag of this
                tenant.
        """
        if (await self.get(secret_id)).type is SecretType.vault:
            self._assert_may_write_vault_secret(caller_roles)
        return await self._repo.set_tags(secret_id, tag_ids)

    async def create(
        self, data: SecretCreate, *, user_id: str, caller_roles: Collection[str]
    ) -> Secret:
        """Create a new Secret, encrypting local entry values before persistence.

        Args:
            data: Fields for the new secret; shape already validated by
                :class:`SecretCreate`.
            user_id: ID of the user creating the secret.
            caller_roles: The caller's effective roles, checked only when the
                new secret is a ``vault`` one.

        Returns:
            The created Secret.

        Raises:
            ForbiddenError: If the new secret is a ``vault`` one and the caller
                is not an admin.
            ValueError: If the service has no tenant to create the secret in.
        """
        if data.type is SecretType.vault:
            self._assert_may_write_vault_secret(caller_roles)
        if data.type is SecretType.local and data.entries:
            if self._tenant_id is None:
                raise ValueError("Creating a secret requires a concrete tenant")
            cipher = await self._ciphers.for_tenant(self._tenant_id)
            encrypted = {
                key: cipher.encrypt(value) for key, value in data.entries.items()
            }
            data = data.model_copy(update={"entries": encrypted})
        return await self._repo.create(data, user_id=user_id)

    async def update(
        self,
        secret_id: str,
        data: SecretUpdate,
        *,
        user_id: str,
        caller_roles: Collection[str],
    ) -> Secret:
        """Apply a partial update, validating the merged per-type shape.

        The effective type is ``data.type`` when provided, else the stored
        type. Fields explicitly sent in the PATCH must fit the effective
        type's shape; fields belonging to the *other* shape that merely remain
        on the stored record (a type switch) are cleared automatically.

        Omitting ``entries`` on a local secret keeps the stored map. Supplying
        it replaces the map wholesale — keys left out are removed — with an
        empty-string value meaning "keep the ciphertext already stored under
        this key", the only way a client can preserve a value it never sees.

        Args:
            secret_id: Identifier of the secret to update.
            data: Fields to update.
            user_id: ID of the user performing the update.
            caller_roles: The caller's effective roles, checked only when the
                secret is, or this update would make it, a ``vault`` one.

        Returns:
            The updated Secret.

        Raises:
            NotFoundError: If no secret exists with the given ID.
            ForbiddenError: If the secret is or would become a ``vault`` one
                and the caller is not an admin.
            SecretValidationError: If the merged result violates the effective
                type's shape.
        """
        existing = await self.get(secret_id)
        if SecretType.vault in (existing.type, data.type):
            self._assert_may_write_vault_secret(caller_roles)
        effective_type = data.type or existing.type
        updates: dict[str, str | dict[str, str] | None] = {}

        provided_vault = [
            field for field in _VAULT_FIELDS if getattr(data, field) is not None
        ]
        if effective_type is SecretType.local:
            if provided_vault:
                raise SecretValidationError("A local secret must not set Vault fields")
            if data.entries is not None:
                cipher = await self._ciphers.for_tenant(existing.tenant_id)
                updates["entries"] = self._merge_entries(data.entries, existing, cipher)
            elif existing.type is not SecretType.local:
                raise SecretValidationError(
                    "Switching to a local secret requires at least one entry"
                )
            if existing.type is not SecretType.local:
                updates.update(dict.fromkeys(_VAULT_FIELDS))
        else:
            if data.entries:
                raise SecretValidationError("A vault secret must not set entries")
            for field in _VAULT_FIELDS:
                effective = getattr(data, field) or (
                    getattr(existing, field)
                    if existing.type is SecretType.vault
                    else None
                )
                if effective is None:
                    raise SecretValidationError(
                        "A vault secret requires vaultMount and vaultPath"
                    )
            if existing.type is not SecretType.vault:
                updates["entries"] = {}

        if updates:
            data = data.model_copy(update=updates)
        return await self._repo.update(secret_id, data, user_id=user_id)

    async def delete(self, secret_id: str, *, caller_roles: Collection[str]) -> None:
        """Delete a Secret.

        Header placeholders and skill references that still name the deleted
        secret fail lazily at their next resolution.

        Args:
            secret_id: Identifier of the secret to delete.
            caller_roles: The caller's effective roles, checked only when the
                secret is a ``vault`` one.

        Raises:
            NotFoundError: If no secret exists with the given ID.
            ForbiddenError: If the secret is a ``vault`` one and the caller is
                not an admin.
        """
        if (await self.get(secret_id)).type is SecretType.vault:
            self._assert_may_write_vault_secret(caller_roles)
        await self._repo.delete(secret_id)

    @staticmethod
    def _merge_entries(
        submitted: dict[str, str], existing: Secret, cipher: SecretCipher
    ) -> dict[str, str]:
        """Build the replacement entry map, encrypting every new value.

        Args:
            submitted: The plaintext map from the PATCH body, where an empty
                value means "keep the stored ciphertext for this key".
            existing: The stored secret supplying those retained ciphertexts.
            cipher: The data-key cipher of the secret's tenant.

        Returns:
            The full replacement map of key to ciphertext.

        Raises:
            SecretValidationError: If the result would be empty, or a key with
                an empty value has no stored ciphertext to keep.
        """
        if not submitted:
            raise SecretValidationError("A local secret requires at least one entry")
        stored = existing.entries if existing.type is SecretType.local else {}
        merged: dict[str, str] = {}
        for key, value in submitted.items():
            if value == "":
                if key not in stored:
                    raise SecretValidationError("A new entry requires a value")
                merged[key] = stored[key]
            else:
                merged[key] = cipher.encrypt(value)
        return merged
