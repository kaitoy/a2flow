"""Integration tests for the Secret CRUD endpoints.

The central invariant: no response from any route ever contains an ``entries``
key or any value — neither the submitted plaintext nor the stored ciphertext.
Responses expose only the entry ``keys``.
"""

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.secret_cipher import get_secret_cipher
from models.secret import Secret
from models.user import SYSTEM_USER_ID
from tests._engine import make_test_engine
from tests._envelope import assert_err, assert_ok
from tests._seed import seed_tenant, seed_users, tenant_cipher
from tests.conftest import _install_auth_overrides

#: Headers selecting a plain (non-super-admin) admin of the default tenant.
ADMIN: dict[str, str] = {"X-User-Id": "alice", "X-User-Roles": "admin"}

#: Headers selecting a developer of the default tenant.
DEVELOPER: dict[str, str] = {"X-User-Id": "bob", "X-User-Roles": "developer"}

#: Headers selecting a role-less user of the default tenant.
NOBODY: dict[str, str] = {"X-User-Id": "carol", "X-User-Roles": ""}


@pytest_asyncio.fixture()
async def mem_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Yield a throwaway engine with the schema created and users seeded."""
    eng = await make_test_engine()
    await seed_users(eng)
    await seed_tenant(eng)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture()
async def secrets_client(
    mem_engine: AsyncEngine,
) -> AsyncGenerator[AsyncClient, None]:
    from infrastructure.database import get_session
    from main import app

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSession(mem_engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    _install_auth_overrides(app)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": SYSTEM_USER_ID},
        ) as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


_LOCAL_BODY = {
    "name": "github-token",
    "type": "local",
    "entries": {"token": "tok-123"},
}
_MULTI_BODY = {
    "name": "aws-credentials",
    "type": "local",
    "entries": {"AWS_ACCESS_KEY_ID": "AKIA1", "AWS_SECRET_ACCESS_KEY": "sk-1"},
}
_VAULT_BODY = {
    "name": "vault-token",
    "type": "vault",
    "vaultMount": "secret",
    "vaultPath": "myapp/github",
}


async def _db_secret(mem_engine: AsyncEngine, secret_id: str) -> Secret:
    """Fetch the raw Secret row for ciphertext assertions."""
    async with AsyncSession(mem_engine) as db:
        secret = await db.get(Secret, secret_id)
        assert secret is not None
        return secret


# ---------- create ----------


async def test_create_local_secret_returns_201(secrets_client: AsyncClient) -> None:
    response = await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY)
    assert response.status_code == 201


async def test_create_local_secret_response_has_keys_but_no_values(
    secrets_client: AsyncClient,
) -> None:
    body = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    assert body["name"] == "github-token"
    assert body["type"] == "local"
    assert body["keys"] == ["token"]
    assert "entries" not in body
    assert "value" not in body


async def test_create_multi_entry_secret_lists_every_key_sorted(
    secrets_client: AsyncClient,
) -> None:
    body = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    assert body["keys"] == ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"]
    assert "entries" not in body


async def test_create_vault_secret_response_has_reference_but_no_value(
    secrets_client: AsyncClient,
) -> None:
    body = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    assert body["type"] == "vault"
    assert body["vaultMount"] == "secret"
    assert body["vaultPath"] == "myapp/github"
    assert body["keys"] == []
    assert "entries" not in body


async def test_create_multi_entry_secret_stores_each_value_encrypted(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    body = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    stored = await _db_secret(mem_engine, body["id"])
    cipher = await tenant_cipher(mem_engine)
    assert stored.entries["AWS_ACCESS_KEY_ID"] != "AKIA1"
    assert cipher.decrypt(stored.entries["AWS_ACCESS_KEY_ID"]) == "AKIA1"
    assert cipher.decrypt(stored.entries["AWS_SECRET_ACCESS_KEY"]) == "sk-1"
    # Encrypted with the tenant's data key, never with the master key itself.
    with pytest.raises(ValueError):
        get_secret_cipher().decrypt(stored.entries["AWS_ACCESS_KEY_ID"])


async def test_create_local_secret_without_entries_returns_422(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json={"name": "x", "type": "local"}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_local_secret_with_empty_entry_value_returns_422(
    secrets_client: AsyncClient,
) -> None:
    """The keep-existing sentinel is a PATCH-only affordance; POST rejects it."""
    response = await secrets_client.post(
        "/api/v1/secrets", json={**_LOCAL_BODY, "entries": {"token": ""}}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_local_secret_with_vault_fields_returns_422(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json={**_LOCAL_BODY, "vaultPath": "p"}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_vault_secret_missing_path_returns_422(
    secrets_client: AsyncClient,
) -> None:
    body = {k: v for k, v in _VAULT_BODY.items() if k != "vaultPath"}
    response = await secrets_client.post("/api/v1/secrets", json=body)
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_vault_secret_with_entries_returns_422(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json={**_VAULT_BODY, "entries": {"token": "v"}}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_secret_rejects_non_slug_name(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json={**_LOCAL_BODY, "name": "has space"}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_secret_rejects_non_slug_entry_key(
    secrets_client: AsyncClient,
) -> None:
    """A key with ``/`` would make ``${secret:NAME/KEY}`` ambiguous."""
    response = await secrets_client.post(
        "/api/v1/secrets", json={**_LOCAL_BODY, "entries": {"a/b": "v"}}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_create_secret_duplicate_name_returns_409(
    secrets_client: AsyncClient,
) -> None:
    await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY)
    response = await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY)
    assert_err(response, code="CONFLICT_UNIQUE", status=409)


# ---------- list / get ----------


async def test_list_secrets_empty_initially(secrets_client: AsyncClient) -> None:
    response = await secrets_client.get("/api/v1/secrets")
    assert assert_ok(response) == []


async def test_list_secrets_returns_created_without_values(
    secrets_client: AsyncClient,
) -> None:
    await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY)
    await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY)
    items = assert_ok(await secrets_client.get("/api/v1/secrets"))
    assert len(items) == 2
    assert all("entries" not in item for item in items)


async def test_get_secret_returns_keys_without_values(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    body = assert_ok(await secrets_client.get(f"/api/v1/secrets/{created['id']}"))
    assert body["name"] == "aws-credentials"
    assert body["keys"] == ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"]
    assert "entries" not in body


async def test_get_secret_unknown_id_returns_404(secrets_client: AsyncClient) -> None:
    response = await secrets_client.get("/api/v1/secrets/nonexistent")
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- hidden field query exposure (regression) ----------


async def test_list_secrets_filter_entries_like_returns_400(
    secrets_client: AsyncClient,
) -> None:
    """``like`` skips value coercion -- the field-visibility check is the only
    thing guarding ``entries`` (stored Fernet ciphertext) from a substring oracle."""
    await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY)
    response = await secrets_client.get(
        "/api/v1/secrets", params={"q": "entries:like:a"}
    )
    assert_err(response, code="INVALID_QUERY", status=400)


async def test_list_secrets_filter_entries_eq_returns_400(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.get("/api/v1/secrets", params={"q": "entries:eq:a"})
    assert_err(response, code="INVALID_QUERY", status=400)


async def test_sort_secrets_by_entries_returns_400(secrets_client: AsyncClient) -> None:
    response = await secrets_client.get("/api/v1/secrets", params={"s": "entries"})
    assert_err(response, code="INVALID_QUERY", status=400)


# ---------- patch ----------


async def test_update_secret_rename(secrets_client: AsyncClient) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    body = assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}", json={"name": "renamed"}
        )
    )
    assert body["name"] == "renamed"
    assert "entries" not in body


async def test_update_entries_replaces_ciphertext(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    before = (await _db_secret(mem_engine, created["id"])).entries["token"]
    assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}", json={"entries": {"token": "tok-456"}}
        )
    )
    stored = await _db_secret(mem_engine, created["id"])
    assert stored.entries["token"] != before
    assert (await tenant_cipher(mem_engine)).decrypt(
        stored.entries["token"]
    ) == "tok-456"


async def test_update_omitting_entries_keeps_the_stored_map(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    before = dict((await _db_secret(mem_engine, created["id"])).entries)
    assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}", json={"name": "renamed"}
        )
    )
    assert (await _db_secret(mem_engine, created["id"])).entries == before


async def test_update_entries_replaces_wholesale_dropping_missing_keys(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    body = assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}",
            json={"entries": {"AWS_ACCESS_KEY_ID": "AKIA2"}},
        )
    )
    assert body["keys"] == ["AWS_ACCESS_KEY_ID"]
    stored = await _db_secret(mem_engine, created["id"])
    assert "AWS_SECRET_ACCESS_KEY" not in stored.entries


async def test_update_empty_entry_value_keeps_the_stored_ciphertext(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    """Blank means "keep it" — the only way to preserve a value never sent back."""
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    before = dict((await _db_secret(mem_engine, created["id"])).entries)
    assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}",
            json={
                "entries": {"AWS_ACCESS_KEY_ID": "AKIA2", "AWS_SECRET_ACCESS_KEY": ""}
            },
        )
    )
    stored = await _db_secret(mem_engine, created["id"])
    cipher = await tenant_cipher(mem_engine)
    assert cipher.decrypt(stored.entries["AWS_ACCESS_KEY_ID"]) == "AKIA2"
    assert stored.entries["AWS_SECRET_ACCESS_KEY"] == before["AWS_SECRET_ACCESS_KEY"]


async def test_update_empty_value_for_a_new_key_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}",
        json={"entries": {"token": "", "brand-new": ""}},
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_clearing_every_entry_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}", json={"entries": {}}
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_local_secret_with_vault_fields_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}", json={"vaultPath": "p"}
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_vault_secret_with_entries_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}", json={"entries": {"token": "v"}}
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_switch_local_to_vault_clears_entries(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    body = assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}",
            json={"type": "vault", "vaultMount": "secret", "vaultPath": "p"},
        )
    )
    assert body["type"] == "vault"
    assert body["keys"] == []
    assert (await _db_secret(mem_engine, created["id"])).entries == {}


async def test_update_switch_local_to_vault_missing_fields_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}", json={"type": "vault"}
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_switch_vault_to_local_clears_vault_fields(
    secrets_client: AsyncClient, mem_engine: AsyncEngine
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    body = assert_ok(
        await secrets_client.patch(
            f"/api/v1/secrets/{created['id']}",
            json={"type": "local", "entries": {"token": "tok-789"}},
        )
    )
    assert body["type"] == "local"
    assert body["vaultMount"] is None
    assert body["vaultPath"] is None
    assert body["keys"] == ["token"]
    stored = await _db_secret(mem_engine, created["id"])
    assert (await tenant_cipher(mem_engine)).decrypt(
        stored.entries["token"]
    ) == "tok-789"


async def test_update_switch_vault_to_local_without_entries_returns_422(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}", json={"type": "local"}
    )
    assert_err(response, code="INVALID_SECRET", status=422)


async def test_update_secret_unknown_id_returns_404(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.patch(
        "/api/v1/secrets/nonexistent", json={"name": "x"}
    )
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- delete ----------


async def test_delete_secret_returns_200(secrets_client: AsyncClient) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY), status=201
    )
    response = await secrets_client.delete(f"/api/v1/secrets/{created['id']}")
    assert assert_ok(response, status=200) is None


async def test_delete_secret_unknown_id_returns_404(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.delete("/api/v1/secrets/nonexistent")
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- entry keys ----------


class _FakeVault:
    """Stand-in VaultClient whose KV v2 path holds two entries."""

    async def read_kv2(self, mount: str, path: str) -> dict[str, str]:
        return {"username": "octocat", "token": "tok-live"}


def _use_vault(vault: object | None) -> None:
    """Point the app's Vault dependency at a stand-in for the current test.

    The ``secrets_client`` fixture clears every override afterwards, so this
    needs no teardown of its own.
    """
    from dependencies.service import get_tenant_vaults
    from main import app

    class _Vaults:
        async def client_for(self, tenant_id: str) -> object | None:
            return vault

    app.dependency_overrides[get_tenant_vaults] = _Vaults


async def test_list_keys_of_local_secret_returns_sorted_keys(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    body = assert_ok(await secrets_client.get(f"/api/v1/secrets/{created['id']}/keys"))
    assert body == ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"]


async def test_list_keys_of_local_secret_leaks_no_value(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_MULTI_BODY), status=201
    )
    response = await secrets_client.get(f"/api/v1/secrets/{created['id']}/keys")
    assert_ok(response)
    assert "AKIA1" not in response.text
    assert "sk-1" not in response.text


async def test_list_keys_of_vault_secret_reads_the_path(
    secrets_client: AsyncClient,
) -> None:
    _use_vault(_FakeVault())
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    response = await secrets_client.get(f"/api/v1/secrets/{created['id']}/keys")
    assert assert_ok(response) == ["token", "username"]
    # The read pulls the whole data object; only the keys may reach the client.
    assert "octocat" not in response.text
    assert "tok-live" not in response.text


async def test_list_keys_of_vault_secret_without_vault_returns_502(
    secrets_client: AsyncClient,
) -> None:
    _use_vault(None)
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY), status=201
    )
    response = await secrets_client.get(f"/api/v1/secrets/{created['id']}/keys")
    assert_err(response, code="SECRET_RESOLUTION_FAILED", status=502)


async def test_list_keys_unknown_id_returns_404(secrets_client: AsyncClient) -> None:
    response = await secrets_client.get("/api/v1/secrets/nonexistent/keys")
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- role gates ----------


async def test_an_admin_may_create_a_secret(secrets_client: AsyncClient) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json=_LOCAL_BODY, headers=ADMIN
    )
    assert response.status_code == 201


async def test_a_developer_may_create_a_secret(secrets_client: AsyncClient) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json=_LOCAL_BODY, headers=DEVELOPER
    )
    assert response.status_code == 201


async def test_a_role_less_user_may_not_create_a_secret(
    secrets_client: AsyncClient,
) -> None:
    response = await secrets_client.post(
        "/api/v1/secrets", json=_LOCAL_BODY, headers=NOBODY
    )
    assert_err(response, "FORBIDDEN", 403)


async def test_a_role_less_user_may_still_read_secrets(
    secrets_client: AsyncClient,
) -> None:
    await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY, headers=ADMIN)
    response = await secrets_client.get("/api/v1/secrets", headers=NOBODY)
    assert response.status_code == 200


async def test_a_role_less_user_may_not_delete_a_secret(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY, headers=ADMIN),
        status=201,
    )
    response = await secrets_client.delete(
        f"/api/v1/secrets/{created['id']}", headers=NOBODY
    )
    assert_err(response, "FORBIDDEN", 403)


async def test_a_developer_may_update_a_secret(secrets_client: AsyncClient) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY, headers=ADMIN),
        status=201,
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}",
        json={"name": "renamed"},
        headers=DEVELOPER,
    )
    assert response.status_code == 200


async def test_a_developer_may_set_secret_tags(secrets_client: AsyncClient) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_LOCAL_BODY, headers=ADMIN),
        status=201,
    )
    response = await secrets_client.put(
        f"/api/v1/secrets/{created['id']}/tags",
        json={"tagIds": []},
        headers=DEVELOPER,
    )
    assert response.status_code == 200


async def test_a_developer_may_not_create_a_vault_secret(
    secrets_client: AsyncClient,
) -> None:
    """Choosing a Vault path is reading it with the tenant's credential."""
    response = await secrets_client.post(
        "/api/v1/secrets", json=_VAULT_BODY, headers=DEVELOPER
    )
    assert_err(response, "FORBIDDEN", 403)


#: Every write to an existing secret, as ``(method, path suffix, body)``.
_SECRET_WRITES = [
    ("PATCH", "", {"name": "renamed"}),
    ("PATCH", "", {"vaultPath": "other/path"}),
    ("PUT", "/tags", {"tagIds": []}),
    ("DELETE", "", None),
]


@pytest.mark.parametrize(("method", "suffix", "body"), _SECRET_WRITES)
async def test_a_developer_may_not_write_a_vault_secret(
    secrets_client: AsyncClient,
    method: str,
    suffix: str,
    body: dict[str, object] | None,
) -> None:
    """Every field of a vault secret is the admin's, not just its path."""
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY, headers=ADMIN),
        status=201,
    )
    response = await secrets_client.request(
        method,
        f"/api/v1/secrets/{created['id']}{suffix}",
        json=body,
        headers=DEVELOPER,
    )
    assert_err(response, "FORBIDDEN", 403)


@pytest.mark.parametrize(("method", "suffix", "body"), _SECRET_WRITES)
async def test_an_admin_may_write_a_vault_secret(
    secrets_client: AsyncClient,
    method: str,
    suffix: str,
    body: dict[str, object] | None,
) -> None:
    created = assert_ok(
        await secrets_client.post("/api/v1/secrets", json=_VAULT_BODY, headers=ADMIN),
        status=201,
    )
    response = await secrets_client.request(
        method,
        f"/api/v1/secrets/{created['id']}{suffix}",
        json=body,
        headers=ADMIN,
    )
    assert_ok(response)


async def test_a_developer_may_not_turn_a_local_secret_into_a_vault_one(
    secrets_client: AsyncClient,
) -> None:
    created = assert_ok(
        await secrets_client.post(
            "/api/v1/secrets", json=_LOCAL_BODY, headers=DEVELOPER
        ),
        status=201,
    )
    response = await secrets_client.patch(
        f"/api/v1/secrets/{created['id']}",
        json={"type": "vault", "vaultMount": "secret", "vaultPath": "p"},
        headers=DEVELOPER,
    )
    assert_err(response, "FORBIDDEN", 403)
