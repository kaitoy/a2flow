"""End-to-end tests for personal access tokens and service accounts.

Runs the real authentication stack (no dependency overrides): sessions are
opened by ``/auth/login``, and tokens are sent in the ``X-A2FLOW-ACCESS-TOKEN``
header, exactly as an API client would.
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from dependencies.auth import CSRF_COOKIE_NAME, CSRF_HEADER_NAME, PAT_HEADER_NAME
from infrastructure.password import hash_password
from models.knowledge import KnowledgeBase
from models.personal_access_token import PersonalAccessToken
from models.tag import KnowledgeBaseTag, Tag
from models.tenant import Tenant
from models.user import SYSTEM_USER_ID, Role, User
from models.user_group import UserGroup, UserGroupMember
from tests._engine import make_test_engine
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_tenant, seed_users

_PATH = "/api/v1/personal-access-tokens"
_PASSWORD = "correct-horse-battery"
_OTHER_TENANT = "tenant-other"


def _user(user_id: str, roles: list[Role], **extra: Any) -> User:
    """Build a seedable user of the default tenant, signing in with :data:`_PASSWORD`."""
    service_account = extra.pop("service_account", False)
    return User(
        id=user_id,
        username=user_id,
        first_name=user_id,
        last_name="Test",
        password=None if service_account else hash_password(_PASSWORD),
        service_account=service_account,
        email=f"{user_id}@test.local",
        roles=[r.value for r in roles],
        tenant_id=extra.pop("tenant_id", DEFAULT_TEST_TENANT_ID),
        created_by=SYSTEM_USER_ID,
        updated_by=SYSTEM_USER_ID,
        **extra,
    )


@pytest_asyncio.fixture()
async def env() -> AsyncGenerator[tuple[AsyncEngine, Any], None]:
    """Yield the engine and a factory of clients sharing it, one cookie jar each.

    Seeds ``admin`` (admin), ``dev`` (developer), ``svc`` (a developer service
    account), and ``stranger`` (a user of another tenant).
    """
    from infrastructure.database import get_session
    from main import app

    engine = await make_test_engine()
    await seed_users(engine, ids=())
    await seed_tenant(engine, _OTHER_TENANT)
    async with AsyncSession(engine) as session:
        session.add_all(
            [
                _user("admin", [Role.admin]),
                _user("dev", [Role.developer]),
                _user("svc", [Role.developer], service_account=True),
                _user("stranger", [Role.developer], tenant_id=_OTHER_TENANT),
            ]
        )
        await session.commit()

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    clients: list[AsyncClient] = []

    def make_client() -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        clients.append(client)
        return client

    try:
        yield engine, make_client
    finally:
        for client in clients:
            await client.aclose()
        app.dependency_overrides.clear()
        await engine.dispose()


async def _login(client: AsyncClient, username: str) -> AsyncClient:
    """Sign ``client`` in as ``username`` and set its CSRF header."""
    assert_ok(
        await client.post(
            "/api/v1/auth/login",
            json={
                "username": username,
                "password": _PASSWORD,
                "tenantName": DEFAULT_TEST_TENANT_ID,
            },
        )
    )
    client.headers[CSRF_HEADER_NAME] = client.cookies[CSRF_COOKIE_NAME]
    return client


async def _issue(
    client: AsyncClient, user_id: str, scopes: dict[str, str], **extra: Any
) -> dict[str, Any]:
    """Issue a token through ``client`` and return the created record."""
    body = {"userId": user_id, "name": "ci", "scopes": scopes, **extra}
    created: dict[str, Any] = assert_ok(await client.post(_PATH, json=body), status=201)
    return created


def _pat_client(make_client: Any, token: str) -> AsyncClient:
    """Return a cookie-less client authenticating with ``token``."""
    client: AsyncClient = make_client()
    client.headers[PAT_HEADER_NAME] = token
    return client


@pytest.mark.asyncio
async def test_admin_issues_token_shown_once(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    created = await _issue(admin, "svc", {"workflows": "read"})
    assert created["token"].startswith("a2fpat_")
    assert created["tokenPrefix"] == created["token"][: len(created["tokenPrefix"])]
    assert "tokenHash" not in created

    listed = assert_ok(await admin.get(_PATH, params={"q": "userId:eq:svc"}))
    assert [t["id"] for t in listed] == [created["id"]]
    assert "token" not in listed[0] and "tokenHash" not in listed[0]


@pytest.mark.asyncio
async def test_token_reads_within_scope_and_roles(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    created = await _issue(admin, "svc", {"tags": "read", "users": "write"})
    pat = _pat_client(make_client, created["token"])

    assert_ok(await pat.get("/api/v1/tags"))
    # Outside the scopes: no workflows scope at all, and only read on tags.
    assert_err(await pat.get("/api/v1/workflows"), code="FORBIDDEN", status=403)
    assert_err(
        await pat.post("/api/v1/tags", json={"name": "x"}),
        code="FORBIDDEN",
        status=403,
    )
    # In scope, but beyond the owner's roles: creating a user needs admin.
    assert_err(
        await pat.post(
            "/api/v1/users",
            json={
                "username": "x",
                "firstName": "x",
                "lastName": "x",
                "email": "x@example.com",
                "serviceAccount": True,
            },
        ),
        code="FORBIDDEN",
        status=403,
    )
    # A token never manages tokens, nor reaches the cookie-only auth routes.
    assert_err(await pat.get(_PATH), code="FORBIDDEN", status=403)
    assert_err(await pat.get("/api/v1/auth/me"), code="FORBIDDEN", status=403)


@pytest.mark.asyncio
async def test_token_write_needs_no_csrf_and_ignores_impersonation(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    token = (await _issue(admin, "dev", {"tags": "write"}))["token"]
    pat = _pat_client(make_client, token)
    pat.headers["X-Impersonate-User-Id"] = "admin"

    created = assert_ok(await pat.post("/api/v1/tags", json={"name": "t"}), status=201)
    assert created["createdBy"] == "dev"


@pytest.mark.asyncio
async def test_access_control_tags_apply_to_tokens(env: Any) -> None:
    engine, make_client = env
    async with AsyncSession(engine) as session:
        session.add(
            Tag(
                id="gate",
                name="gate",
                access_control=True,
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        session.add(
            KnowledgeBase(
                id="hidden",
                name="hidden",
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.flush()
        session.add(KnowledgeBaseTag(resource_id="hidden", tag_id="gate"))
        await session.commit()
    admin = await _login(make_client(), "admin")
    token = (await _issue(admin, "svc", {"knowledge-bases": "read"}))["token"]

    assert_ok(await admin.get("/api/v1/knowledge-bases/hidden"))
    assert_err(
        await _pat_client(make_client, token).get("/api/v1/knowledge-bases/hidden"),
        code="NOT_FOUND",
        status=404,
    )


@pytest.mark.asyncio
async def test_expired_revoked_and_disabled_tokens_are_refused(env: Any) -> None:
    engine, make_client = env
    admin = await _login(make_client(), "admin")
    scopes = {"workflows": "read"}
    expired = await _issue(admin, "svc", scopes)
    revoked = await _issue(admin, "svc", scopes)
    disabled = await _issue(admin, "dev", scopes)
    async with AsyncSession(engine) as session:
        await session.exec(
            update(PersonalAccessToken)
            .where(col(PersonalAccessToken.id) == expired["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await session.commit()
    assert_ok(await admin.delete(f"{_PATH}/{revoked['id']}"))
    assert_ok(await admin.patch("/api/v1/users/dev", json={"enabled": False}))

    for token in (expired, revoked, disabled):
        response = await _pat_client(make_client, token["token"]).get(
            "/api/v1/workflows"
        )
        assert_err(response, code="UNAUTHENTICATED", status=401)
    assert_err(
        await _pat_client(make_client, "a2fpat_nope").get("/api/v1/workflows"),
        code="UNAUTHENTICATED",
        status=401,
    )


@pytest.mark.asyncio
async def test_deleting_the_owner_deletes_tokens(env: Any) -> None:
    engine, make_client = env
    admin = await _login(make_client(), "admin")
    # dev owns a tag, so the delete falls back to a soft delete.
    dev = await _login(make_client(), "dev")
    assert_ok(await dev.post("/api/v1/tags", json={"name": "mine"}), status=201)
    await _issue(admin, "dev", {"workflows": "read"})
    await _issue(admin, "svc", {"workflows": "read"})

    assert_ok(await admin.delete("/api/v1/users/dev"))
    assert_ok(await admin.delete("/api/v1/users/svc"))
    async with AsyncSession(engine) as session:
        assert (await session.exec(select(PersonalAccessToken))).all() == []


@pytest.mark.asyncio
async def test_expiry_must_be_in_the_future_and_scopes_non_empty(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    for body in (
        {
            "userId": "svc",
            "name": "x",
            "scopes": {"workflows": "read"},
            "expiresAt": past,
        },
        {"userId": "svc", "name": "x", "scopes": {}},
        {"userId": "svc", "name": "x", "scopes": {"personal-access-tokens": "read"}},
    ):
        assert_err(
            await admin.post(_PATH, json=body), code="VALIDATION_ERROR", status=422
        )


@pytest.mark.asyncio
async def test_admin_cannot_issue_outside_the_tenant(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    for user_id in ("stranger", SYSTEM_USER_ID, "nobody"):
        assert_err(
            await admin.post(
                _PATH,
                json={"userId": user_id, "name": "x", "scopes": {"tags": "read"}},
            ),
            code="NOT_FOUND",
            status=404,
        )


@pytest.mark.asyncio
async def test_only_a_super_admin_issues_tokens_to_an_admin(env: Any) -> None:
    engine, make_client = env
    async with AsyncSession(engine) as session:
        session.add_all(
            [
                _user("admin2", [Role.admin]),
                # Admin through a group only: just as privileged.
                _user("groupadmin", []),
                _user("root", [Role.super_admin], tenant_id=None),
                UserGroup(
                    id="admins",
                    name="admins",
                    roles=[Role.admin.value],
                    tenant_id=DEFAULT_TEST_TENANT_ID,
                    created_by=SYSTEM_USER_ID,
                    updated_by=SYSTEM_USER_ID,
                ),
            ]
        )
        await session.flush()
        session.add(UserGroupMember(group_id="admins", user_id="groupadmin"))
        await session.commit()
    admin = await _login(make_client(), "admin")
    scopes = {"tags": "read"}
    for owner in ("admin2", "groupadmin"):
        assert_err(
            await admin.post(
                _PATH, json={"userId": owner, "name": "x", "scopes": scopes}
            ),
            code="FORBIDDEN",
            status=403,
        )
    # An admin's own token, and a token for a non-admin, are still fine.
    await _issue(admin, "admin", scopes)
    await _issue(admin, "dev", scopes)

    root = make_client()
    assert_ok(
        await root.post(
            "/api/v1/auth/login", json={"username": "root", "password": _PASSWORD}
        )
    )
    root.headers[CSRF_HEADER_NAME] = root.cookies[CSRF_COOKIE_NAME]
    root.headers["X-Tenant-Id"] = DEFAULT_TEST_TENANT_ID
    await _issue(root, "admin2", scopes)


@pytest.mark.asyncio
async def test_self_issue_follows_the_tenant_setting(env: Any) -> None:
    engine, make_client = env
    admin = await _login(make_client(), "admin")
    dev = await _login(make_client(), "dev")
    body = {"userId": "dev", "name": "mine", "scopes": {"tags": "read"}}
    assert_err(await dev.post(_PATH, json=body), code="FORBIDDEN", status=403)

    me = assert_ok(await dev.get("/api/v1/auth/me"))
    assert me["userPatsAllowedByTenant"] is False
    assert_ok(await admin.patch("/api/v1/admin-settings", json={"allowUserPats": True}))
    me = assert_ok(await dev.get("/api/v1/auth/me"))
    assert me["userPatsAllowedByTenant"] is True
    mine = assert_ok(await dev.post(_PATH, json=body), status=201)
    assert_err(
        await dev.post(_PATH, json={**body, "userId": "svc"}),
        code="FORBIDDEN",
        status=403,
    )
    theirs = await _issue(admin, "svc", {"tags": "read"})

    # A member sees and revokes only their own tokens; the admin sees all.
    assert [t["id"] for t in assert_ok(await dev.get(_PATH))] == [mine["id"]]
    assert len(assert_ok(await admin.get(_PATH))) == 2
    assert_err(
        await dev.delete(f"{_PATH}/{theirs['id']}"), code="NOT_FOUND", status=404
    )

    # Turning the setting off stops new tokens, not issued ones.
    assert_ok(
        await admin.patch("/api/v1/admin-settings", json={"allowUserPats": False})
    )
    assert_err(await dev.post(_PATH, json=body), code="FORBIDDEN", status=403)
    assert_ok(await _pat_client(make_client, mine["token"]).get("/api/v1/tags"))
    assert_ok(await dev.delete(f"{_PATH}/{mine['id']}"))
    async with AsyncSession(engine) as session:
        tenant = await session.get(Tenant, DEFAULT_TEST_TENANT_ID)
        assert tenant is not None and not tenant.allow_user_pats


@pytest.mark.asyncio
async def test_password_change_pending_still_issues_and_uses_tokens(env: Any) -> None:
    engine, make_client = env
    async with AsyncSession(engine) as session:
        await session.exec(
            update(User).where(col(User.id) == "dev").values(must_change_password=True)
        )
        await session.commit()
    admin = await _login(make_client(), "admin")
    assert_ok(await admin.patch("/api/v1/admin-settings", json={"allowUserPats": True}))
    dev = await _login(make_client(), "dev")

    assert_err(
        await dev.get("/api/v1/tags"), code="PASSWORD_CHANGE_REQUIRED", status=403
    )
    created = assert_ok(
        await dev.post(
            _PATH, json={"userId": "dev", "name": "x", "scopes": {"tags": "read"}}
        ),
        status=201,
    )
    assert_ok(await _pat_client(make_client, created["token"]).get("/api/v1/tags"))


@pytest.mark.asyncio
async def test_service_account_cannot_sign_in(env: Any) -> None:
    engine, make_client = env
    async with AsyncSession(engine) as session:
        # Even with a password somehow set, a service account cannot sign in.
        await session.exec(
            update(User)
            .where(col(User.id) == "svc")
            .values(password=hash_password(_PASSWORD))
        )
        await session.commit()
    response = await make_client().post(
        "/api/v1/auth/login",
        json={
            "username": "svc",
            "password": _PASSWORD,
            "tenantName": DEFAULT_TEST_TENANT_ID,
        },
    )
    assert_err(response, code="UNAUTHENTICATED", status=401)


@pytest.mark.asyncio
async def test_service_account_shape_is_validated(env: Any) -> None:
    _, make_client = env
    admin = await _login(make_client(), "admin")
    base = {
        "username": "bot",
        "firstName": "Bot",
        "lastName": "Account",
        "email": "bot@example.com",
        "serviceAccount": True,
    }
    created = assert_ok(await admin.post("/api/v1/users", json=base), status=201)
    assert created["serviceAccount"] is True
    assert created["hasPassword"] is False
    assert created["mustChangePassword"] is False

    for extra in ({"password": "long-enough-password"}, {"totpEnabled": True}):
        assert_err(
            await admin.post(
                "/api/v1/users", json={**base, "username": "bot2", **extra}
            ),
            code="INVALID_USER",
            status=422,
        )
    for patch in ({"password": "long-enough-password"}, {"totpEnabled": True}):
        assert_err(
            await admin.patch(f"/api/v1/users/{created['id']}", json=patch),
            code="INVALID_USER",
            status=422,
        )
    # serviceAccount is create-only: a PATCH cannot turn it off.
    patched = assert_ok(
        await admin.patch(
            f"/api/v1/users/{created['id']}", json={"serviceAccount": False}
        )
    )
    assert patched["serviceAccount"] is True
