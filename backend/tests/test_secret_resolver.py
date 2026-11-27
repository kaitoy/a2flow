"""Unit tests for ${secret:NAME/KEY} placeholder resolution."""

from typing import cast

import pytest
from cryptography.fernet import Fernet

from infrastructure import google_token
from infrastructure.secret_cipher import SecretCipher
from infrastructure.secret_resolver import (
    PLACEHOLDER_PATTERN,
    SecretResolver,
    split_secret_ref,
)
from infrastructure.tenant_cipher import TenantCiphers
from infrastructure.vault_client import VaultClient, VaultError
from models.secret import Secret, SecretType
from models.user import SYSTEM_USER_ID
from repositories.exceptions import SecretResolutionError
from repositories.secret import SecretRepository

_CIPHER = SecretCipher(Fernet.generate_key())


class _FakeCiphers:
    """Stand-in TenantCiphers: tenant ``t-1`` holds :data:`_CIPHER`, others a fresh key."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def for_tenant(self, tenant_id: str) -> SecretCipher:
        self.asked.append(tenant_id)
        return _CIPHER if tenant_id == "t-1" else SecretCipher(Fernet.generate_key())


class _FakeRepo:
    """In-memory stand-in implementing the one lookup the resolver uses."""

    def __init__(self, secrets: list[Secret]) -> None:
        self._by_name = {s.name: s for s in secrets}
        self.lookups = 0

    async def get_by_name(self, name: str) -> Secret | None:
        self.lookups += 1
        return self._by_name.get(name)


class _FakeVault:
    """Stand-in VaultClient returning a data map derived from the reference."""

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def read_kv2(self, mount: str, path: str) -> dict[str, str]:
        if self._fail:
            raise VaultError("sealed")
        return {
            "token": f"vault:{mount}/{path}/token",
            "username": f"vault:{mount}/{path}/username",
        }


def _local_secret(name: str, **entries: str) -> Secret:
    return Secret(
        name=name,
        type=SecretType.local,
        entries={key: _CIPHER.encrypt(value) for key, value in entries.items()},
        tenant_id="t-1",
        created_by=SYSTEM_USER_ID,
        updated_by=SYSTEM_USER_ID,
    )


def _vault_secret(name: str) -> Secret:
    return Secret(
        name=name,
        type=SecretType.vault,
        vault_mount="secret",
        vault_path="myapp/github",
        tenant_id="t-1",
        created_by=SYSTEM_USER_ID,
        updated_by=SYSTEM_USER_ID,
    )


class _FakeVaults:
    """Stand-in TenantVaults handing each tenant the client configured for it."""

    def __init__(self, by_tenant: dict[str, _FakeVault]) -> None:
        self._by_tenant = by_tenant
        self.asked: list[str] = []

    async def client_for(self, tenant_id: str) -> VaultClient | None:
        self.asked.append(tenant_id)
        return cast("VaultClient | None", self._by_tenant.get(tenant_id))


def _resolver(
    secrets: list[Secret],
    *,
    vault: _FakeVault | None = None,
) -> tuple[SecretResolver, _FakeRepo]:
    repo = _FakeRepo(secrets)
    resolver = SecretResolver(
        cast(SecretRepository, repo),
        cast(TenantCiphers, _FakeCiphers()),
        _FakeVaults({} if vault is None else {"t-1": vault}),
    )
    return resolver, repo


def test_split_secret_ref_separates_name_and_key() -> None:
    assert split_secret_ref("api-key/token") == ("api-key", "token")


def test_split_secret_ref_without_key_yields_none() -> None:
    assert split_secret_ref("api-key") == ("api-key", None)


async def test_resolve_value_decrypts_local_entry() -> None:
    resolver, _ = _resolver([_local_secret("api-key", token="plain-1")])
    assert await resolver.resolve_value("api-key", "token") == "plain-1"


async def test_resolve_value_picks_the_requested_entry() -> None:
    resolver, _ = _resolver([_local_secret("aws", ID="the-id", KEY="the-key")])
    assert await resolver.resolve_value("aws", "ID") == "the-id"
    assert await resolver.resolve_value("aws", "KEY") == "the-key"


async def test_resolve_value_decrypts_with_the_secrets_own_tenant_key() -> None:
    """A local value is decrypted with its own tenant's data key, no other."""
    ciphers = _FakeCiphers()
    resolver = SecretResolver(
        cast(SecretRepository, _FakeRepo([_local_secret("api-key", token="p")])),
        cast(TenantCiphers, ciphers),
        _FakeVaults({}),
    )
    assert await resolver.resolve_value("api-key", "token") == "p"
    assert ciphers.asked == ["t-1"]


async def test_resolve_value_under_another_tenants_key_raises() -> None:
    """A ciphertext moved into another tenant's secret does not decrypt there."""
    moved = _local_secret("api-key", token="p")
    moved.tenant_id = "t-2"
    resolver, _ = _resolver([moved])
    with pytest.raises(SecretResolutionError, match="api-key"):
        await resolver.resolve_value("api-key", "token")


async def test_resolve_value_unknown_name_raises() -> None:
    resolver, _ = _resolver([])
    with pytest.raises(SecretResolutionError, match="api-key"):
        await resolver.resolve_value("api-key", "token")


async def test_resolve_value_unknown_key_raises() -> None:
    resolver, _ = _resolver([_local_secret("api-key", token="plain-1")])
    with pytest.raises(SecretResolutionError, match="api-key"):
        await resolver.resolve_value("api-key", "nope")


async def test_resolve_value_undecryptable_ciphertext_raises() -> None:
    broken = _local_secret("api-key", token="x")
    broken.entries["token"] = SecretCipher(Fernet.generate_key()).encrypt("x")
    resolver, _ = _resolver([broken])
    with pytest.raises(SecretResolutionError, match="api-key"):
        await resolver.resolve_value("api-key", "token")


async def test_resolve_value_reads_vault_secret() -> None:
    resolver, _ = _resolver([_vault_secret("gh")], vault=_FakeVault())
    assert (
        await resolver.resolve_value("gh", "token") == "vault:secret/myapp/github/token"
    )


async def test_resolve_value_reads_vault_of_the_secrets_own_tenant() -> None:
    """A secret is read with its own tenant's Vault, never another tenant's."""
    vaults = _FakeVaults({"t-2": _FakeVault()})
    resolver = SecretResolver(
        cast(SecretRepository, _FakeRepo([_vault_secret("gh")])),
        cast(TenantCiphers, _FakeCiphers()),
        vaults,
    )
    with pytest.raises(SecretResolutionError, match="Vault"):
        await resolver.resolve_value("gh", "token")
    assert vaults.asked == ["t-1"]


async def test_resolve_value_vault_unknown_key_raises() -> None:
    resolver, _ = _resolver([_vault_secret("gh")], vault=_FakeVault())
    with pytest.raises(SecretResolutionError, match="gh"):
        await resolver.resolve_value("gh", "nope")


async def test_resolve_value_vault_unconfigured_raises() -> None:
    resolver, _ = _resolver([_vault_secret("gh")], vault=None)
    with pytest.raises(SecretResolutionError, match="Vault"):
        await resolver.resolve_value("gh", "token")


async def test_resolve_value_vault_failure_raises() -> None:
    resolver, _ = _resolver([_vault_secret("gh")], vault=_FakeVault(fail=True))
    with pytest.raises(SecretResolutionError, match="gh"):
        await resolver.resolve_value("gh", "token")


async def test_resolve_ref_resolves_name_and_key() -> None:
    resolver, _ = _resolver([_local_secret("api-key", token="plain-1")])
    assert await resolver.resolve_ref("api-key/token") == "plain-1"


async def test_resolve_ref_without_key_raises() -> None:
    resolver, _ = _resolver([_local_secret("api-key", token="plain-1")])
    with pytest.raises(SecretResolutionError, match="api-key"):
        await resolver.resolve_ref("api-key")


async def test_list_keys_returns_local_entry_keys_sorted() -> None:
    # vault is None here: listing a local secret's keys must never need Vault.
    resolver, _ = _resolver([_local_secret("aws", KEY="b", ID="a")])
    assert await resolver.list_keys(_local_secret("aws", KEY="b", ID="a")) == [
        "ID",
        "KEY",
    ]


async def test_list_keys_reads_vault_path_and_drops_values() -> None:
    secret = _vault_secret("gh")
    resolver, _ = _resolver([secret], vault=_FakeVault())
    assert await resolver.list_keys(secret) == ["token", "username"]


async def test_list_keys_vault_unconfigured_raises() -> None:
    secret = _vault_secret("gh")
    resolver, _ = _resolver([secret], vault=None)
    with pytest.raises(SecretResolutionError, match="Vault"):
        await resolver.list_keys(secret)


async def test_list_keys_vault_failure_raises() -> None:
    secret = _vault_secret("gh")
    resolver, _ = _resolver([secret], vault=_FakeVault(fail=True))
    with pytest.raises(SecretResolutionError, match="gh"):
        await resolver.list_keys(secret)


async def test_resolve_text_replaces_multiple_placeholders() -> None:
    resolver, _ = _resolver([_local_secret("aws", ID="AAA", KEY="BBB")])
    result = await resolver.resolve_text("x ${secret:aws/ID} y ${secret:aws/KEY} z")
    assert result == "x AAA y BBB z"


async def test_resolve_text_rejects_placeholder_without_key() -> None:
    """A key-less placeholder fails loudly rather than passing through as text.

    Leaving it unsubstituted would hand the literal ``${secret:a}`` to the MCP
    server as if it were the credential.
    """
    resolver, _ = _resolver([_local_secret("a", token="AAA")])
    with pytest.raises(SecretResolutionError, match="a"):
        await resolver.resolve_text("x ${secret:a} y")


async def test_resolve_text_rejects_key_less_placeholder_on_single_entry() -> None:
    """Even an unambiguous single-entry secret requires an explicit key."""
    resolver, _ = _resolver([_local_secret("solo", only="AAA")])
    with pytest.raises(SecretResolutionError, match="solo"):
        await resolver.resolve_text("${secret:solo}")


async def test_resolve_text_without_placeholder_is_untouched_and_free() -> None:
    resolver, repo = _resolver([_local_secret("a", token="AAA")])
    assert await resolver.resolve_text("Bearer literal-token") == "Bearer literal-token"
    assert repo.lookups == 0


async def test_resolve_text_mints_gcp_tokens_beside_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    minted_from: list[str] = []

    def fake_access_token(info_json: str) -> str:
        minted_from.append(info_json)
        return "ya29.tok"

    monkeypatch.setattr(google_token, "_access_token", fake_access_token)
    resolver, _ = _resolver([_local_secret("a", k="AAA", cred="{json}")])

    result = await resolver.resolve_text("${secret:a/k} Bearer ${gcp-token:a/cred}")

    assert result == "AAA Bearer ya29.tok"
    assert minted_from == ["{json}"]


@pytest.mark.parametrize(
    ("text", "minted"),
    [
        ("${secret:${gcp-token:mine/cred}}", "hidden/k"),
        ("${secret:hid${gcp-token:mine/cred}", "den/k}"),
    ],
    ids=["nested", "spliced"],
)
async def test_resolve_text_never_rescans_a_minted_token(
    monkeypatch: pytest.MonkeyPatch, text: str, minted: str
) -> None:
    """Security findings F1/F3/F4: substituted text is not a placeholder."""
    monkeypatch.setattr(google_token, "_access_token", lambda info_json: minted)
    resolver, repo = _resolver(
        [_local_secret("mine", cred="{}"), _local_secret("hidden", k="SECRET")]
    )

    result = await resolver.resolve_text(text)

    assert result == "${secret:hidden/k}"
    assert repo.lookups == 1  # only ``mine``


async def test_resolve_text_rejects_a_key_less_gcp_token() -> None:
    resolver, repo = _resolver([_local_secret("g", cred="{}")])
    with pytest.raises(SecretResolutionError, match="g"):
        await resolver.resolve_text("${gcp-token:g}")
    assert repo.lookups == 0


def test_placeholder_pattern_rejects_unclosed_repeats_in_linear_time() -> None:
    """Security finding F1: ``[^}]+`` used to backtrack quadratically here."""
    assert list(PLACEHOLDER_PATTERN.finditer("${secret:a/" * 50_000)) == []


async def test_resolve_headers_resolves_values_only() -> None:
    resolver, _ = _resolver([_local_secret("tok", token="T")])
    headers = await resolver.resolve_headers(
        {"Authorization": "Bearer ${secret:tok/token}", "X-Plain": "as-is"}
    )
    assert headers == {"Authorization": "Bearer T", "X-Plain": "as-is"}


async def test_resolve_headers_missing_secret_raises() -> None:
    resolver, _ = _resolver([])
    with pytest.raises(SecretResolutionError, match="nope"):
        await resolver.resolve_headers({"Authorization": "Bearer ${secret:nope/k}"})
