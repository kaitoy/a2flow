"""Resolution of ``${secret:NAME/KEY}`` and ``${gcp-token:NAME/KEY}`` placeholders.

The resolver is the single component that turns a secret *reference* into its
plaintext value, used by every consumer:

* :func:`infrastructure.mcp_client.resolve_connection` resolves placeholders
  inside MCP server header values (streamable HTTP) and environment variable
  values (stdio) before connecting, on behalf of
  :class:`services.mcp_server.MCPServerService` and the agent proxy tools in
  :mod:`infrastructure.mcp_tools`.
* :class:`services.agent_skill_sync.AgentSkillSyncService` resolves an
  AgentSkill's ``repo_auth_password`` (a bare ``NAME/KEY`` reference) before
  cloning.
* :class:`services.secret.SecretService` lists a secret's entry keys — without
  any value — so the admin UI can offer them as a picker.

The module lives in the infrastructure layer (not ``services``) because
:mod:`infrastructure.mcp_tools` needs it: an infrastructure module importing
the services package would create an import cycle through
:mod:`infrastructure.agent`.

A secret holds a map of entries, so every reference must name a key — even when
the secret has exactly one entry. ``local`` entries are decrypted from the
database with the data key of the secret's own tenant
(:class:`infrastructure.tenant_cipher.TenantCiphers`); ``vault`` entries are read live from the HashiCorp Vault the
**secret's own tenant** reads from, with that tenant's credential -- its own
Vault, or the global one logged in to with the tenant's credential for it
(:class:`infrastructure.vault_client.TenantVaults`) -- so a secret never reads
with another tenant's credential.
Every failure
mode — unknown name, missing key, undecryptable ciphertext, Vault error, Vault
not configured — raises :class:`~repositories.exceptions.SecretResolutionError`
naming the secret, so a stale reference fails with an actionable message at use
time.
"""

import re
from typing import Protocol

from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.google_token import mint_token
from infrastructure.tenant_cipher import TenantCiphers
from infrastructure.vault_client import TenantVaults, VaultClient, VaultError
from models.secret import Secret, SecretType
from repositories.exceptions import SecretResolutionError
from repositories.secret import SecretRepository, SqlSecretRepository

#: Matches ``${secret:NAME/KEY}`` and ``${gcp-token:NAME/KEY}`` -- groups are
#: kind, NAME and KEY -- where NAME uses the slug charset enforced by
#: :data:`models.constraints.SecretName`. Both kinds share one pattern so one
#: left-to-right scan finds every reference: the visibility check and the
#: resolution see exactly the same names, and a substituted value is never
#: scanned again (a minted token is attacker-chosen text, so re-reading it
#: could assemble a reference nobody checked).
#:
#: The key group is optional so that a
#: key-less ``${secret:NAME}`` — invalid since a secret became a map of entries
#: — still matches and fails loudly, instead of slipping through unsubstituted
#: and reaching the MCP server as a literal string. It stops at ``$``, ``{``
#: and ``}``, which keeps a run of unclosed ``${secret:a/`` linear, not
#: quadratic, to scan.
PLACEHOLDER_PATTERN = re.compile(
    r"\$\{(secret|gcp-token):([A-Za-z0-9._-]+)(?:/([^}${]+))?\}"
)

#: Reason reported when a reference names a secret but no entry within it.
_MISSING_KEY_REASON = "a key is required: reference the entry as ${KIND:NAME/KEY}"


def split_secret_ref(ref: str) -> tuple[str, str | None]:
    """Split a ``NAME/KEY`` reference into its parts.

    Args:
        ref: The reference to split.

    Returns:
        The secret name and the entry key, the key being ``None`` when the
        reference carries no ``/``.
    """
    name, separator, key = ref.partition("/")
    return (name, key) if separator else (name, None)


class VaultLookup(Protocol):
    """Source of a tenant's Vault client -- :class:`~infrastructure.vault_client.TenantVaults`."""

    async def client_for(self, tenant_id: str) -> VaultClient | None:
        """Return the Vault client ``tenant_id`` reads with, or ``None`` if none."""
        ...


class SecretResolver:
    """Resolves secret references and placeholder-bearing text to plaintext."""

    def __init__(
        self,
        repo: SecretRepository,
        ciphers: TenantCiphers,
        vaults: VaultLookup,
    ) -> None:
        """Initialize the resolver.

        Args:
            repo: Repository used to look secrets up by name.
            ciphers: Source of the data-key cipher of each secret's tenant,
                which decrypts its local values.
            vaults: Source of the Vault client each tenant reads
                ``vault``-type secrets with. A tenant with neither its own
                Vault nor a credential for the global one makes resolving its
                vault secrets fail with :class:`SecretResolutionError`.
        """
        self._repo = repo
        self._ciphers = ciphers
        self._vaults = vaults

    async def is_visible(self, name: str) -> bool:
        """Return whether the caller may reference the named secret.

        Unlike resolution, which is tenant-only so a stored record keeps
        working for whoever runs it, this honours the caller's access-control
        tags: it is what a write of a new reference is checked against.

        Args:
            name: The secret's unique name.

        Returns:
            ``True`` if the secret exists and is not hidden from the caller.
        """
        return await self._repo.get_visible_by_name(name) is not None

    async def resolve_value(self, name: str, key: str) -> str:
        """Return the plaintext value of one entry of the named secret.

        Args:
            name: The secret's unique name.
            key: The entry key within that secret.

        Returns:
            The plaintext entry value.

        Raises:
            SecretResolutionError: If the secret does not exist, holds no such
                entry, its stored ciphertext cannot be decrypted, Vault is not
                configured, or the Vault read fails.
        """
        secret = await self._repo.get_by_name(name)
        if secret is None:
            raise SecretResolutionError(name, "no secret with this name exists")
        if secret.type is SecretType.local:
            return await self._decrypt(secret, key)
        return await self._read_vault(secret, key)

    async def resolve_ref(self, ref: str) -> str:
        """Return the plaintext value named by a bare ``NAME/KEY`` reference.

        Used by fields that store a reference directly rather than embedding it
        in a placeholder, such as an AgentSkill's ``repo_auth_password``.

        Args:
            ref: The reference to resolve.

        Returns:
            The plaintext entry value.

        Raises:
            SecretResolutionError: If the reference omits the key, or the
                referenced entry fails to resolve.
        """
        name, key = split_secret_ref(ref)
        if key is None:
            raise SecretResolutionError(name, _MISSING_KEY_REASON)
        return await self.resolve_value(name, key)

    async def resolve_text(self, text: str) -> str:
        """Replace every placeholder in the text, in one pass over the original.

        ``${secret:NAME/KEY}`` becomes the entry value; ``${gcp-token:NAME/KEY}``
        becomes an access token minted from the credential JSON in that entry
        (:func:`infrastructure.google_token.mint_token`). Substituted values are
        spliced in as text and never scanned again. Text without placeholders
        is returned unchanged (and costs no lookups).

        Args:
            text: The text possibly containing placeholders.

        Returns:
            The text with every placeholder replaced.

        Raises:
            SecretResolutionError: If any placeholder omits its key, any
                referenced entry fails to resolve, or a credential cannot mint
                a token.
        """
        result: list[str] = []
        cursor = 0
        for match in PLACEHOLDER_PATTERN.finditer(text):
            kind, name, key = match.group(1), match.group(2), match.group(3)
            if key is None:
                raise SecretResolutionError(name, _MISSING_KEY_REASON)
            value = await self.resolve_value(name, key)
            if kind == "gcp-token":
                value = await mint_token(name, value)
            result.append(text[cursor : match.start()])
            result.append(value)
            cursor = match.end()
        if not result:
            return text
        result.append(text[cursor:])
        return "".join(result)

    async def resolve_mapping(self, values: dict[str, str]) -> dict[str, str]:
        """Resolve placeholders in every value of a mapping.

        Used for MCP server headers (streamable HTTP) and environment variables
        (stdio), both of which carry secrets the same way.

        Args:
            values: Keys to values, the values possibly containing placeholders.

        Returns:
            A new mapping with all placeholders replaced; keys are untouched.

        Raises:
            SecretResolutionError: If any referenced entry fails to resolve.
        """
        return {key: await self.resolve_text(value) for key, value in values.items()}

    async def list_keys(self, secret: Secret) -> list[str]:
        """Return the sorted entry keys of a secret, exposing no value.

        ``local`` keys are read straight off the stored map (they are kept in
        plaintext precisely so listing them decrypts nothing); ``vault`` keys
        need a live read of the KV v2 path, since a Secret row records only the
        path, never the keys living at it.

        Args:
            secret: The secret whose entry keys are wanted.

        Returns:
            The entry keys in sorted order.

        Raises:
            SecretResolutionError: If a ``vault`` secret's path cannot be read
                (Vault not configured, reference incomplete, or the read fails).
        """
        if secret.type is SecretType.local:
            return sorted(secret.entries)
        return sorted(await self._read_vault_data(secret))

    async def resolve_headers(self, headers: dict[str, str]) -> dict[str, str]:
        """Resolve placeholders in every value of a header mapping.

        Args:
            headers: Header names to values, possibly containing placeholders.

        Returns:
            A new mapping with all placeholders replaced; keys are untouched.

        Raises:
            SecretResolutionError: If any referenced entry fails to resolve.
        """
        return await self.resolve_mapping(headers)

    async def _decrypt(self, secret: Secret, key: str) -> str:
        """Decrypt one entry of a local secret with its tenant's data key.

        Args:
            secret: A ``local``-type secret row.
            key: The entry key to decrypt.

        Returns:
            The plaintext value.

        Raises:
            SecretResolutionError: If the row holds no such entry or decryption
                fails (e.g. the encryption key changed).
        """
        ciphertext = secret.entries.get(key)
        if ciphertext is None:
            raise SecretResolutionError(
                secret.name, "the secret has no entry with this key"
            )
        try:
            cipher = await self._ciphers.for_tenant(secret.tenant_id)
            return cipher.decrypt(ciphertext)
        except ValueError as exc:
            raise SecretResolutionError(secret.name, str(exc)) from exc

    async def _read_vault(self, secret: Secret, key: str) -> str:
        """Read one entry of a vault secret from HashiCorp Vault.

        Args:
            secret: A ``vault``-type secret row.
            key: The key to pick out of the secret's data object.

        Returns:
            The value fetched from Vault.

        Raises:
            SecretResolutionError: If the path cannot be read, or holds no such
                key.
        """
        data = await self._read_vault_data(secret)
        if key not in data:
            raise SecretResolutionError(
                secret.name, "the Vault secret has no entry with this key"
            )
        return data[key]

    async def _read_vault_data(self, secret: Secret) -> dict[str, str]:
        """Read the whole data object of a vault secret's KV v2 path.

        Shared by :meth:`_read_vault`, which picks one key out of the result,
        and :meth:`list_keys`, which keeps only the keys — so the "can this
        path be read at all" guards live in exactly one place.

        Args:
            secret: A ``vault``-type secret row.

        Returns:
            Every key/value pair stored at the referenced path.

        Raises:
            SecretResolutionError: If Vault is not configured, the reference is
                incomplete, or the read fails.
        """
        vault = await self._vaults.client_for(secret.tenant_id)
        if vault is None:
            raise SecretResolutionError(
                secret.name,
                "the tenant has no Vault connection and no credential for the "
                "global Vault",
            )
        if not (secret.vault_mount and secret.vault_path):
            raise SecretResolutionError(secret.name, "incomplete Vault reference")
        try:
            return await vault.read_kv2(secret.vault_mount, secret.vault_path)
        except VaultError as exc:
            raise SecretResolutionError(secret.name, exc.reason) from exc


def tenant_secret_resolver(db: AsyncSession, tenant_id: str) -> SecretResolver:
    """Build a resolver for one tenant's secrets, outside any request scope.

    Unrestricted by access-control tags: callers resolve on behalf of a stored
    record (an MCP connection, a skill clone, an SSO sign-in, an agent's LLM
    key), not of a user browsing secrets.

    Args:
        db: The open database session to read secrets and Vault settings with.
        tenant_id: Tenant the resolved secrets must belong to.

    Returns:
        A resolver reading that tenant's secrets through its Vault.
    """
    return SecretResolver(
        SqlSecretRepository(db, tenant_id=tenant_id),
        TenantCiphers(db),
        TenantVaults(db),
    )
