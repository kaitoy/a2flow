"""Tests for verifying an admin-registered user's email address by a mailed link."""

import json
import re
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from dependencies.service import get_system_settings_service
from infrastructure.email_sender import SmtpConfig
from infrastructure.secret_cipher import get_secret_cipher
from main import app
from models.outbound_email import OutboundEmail
from models.system_settings import SmtpSecurity
from models.user import SYSTEM_USER_ID, User, UserUpdate
from repositories.user import SqlUserRepository
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_tenant
from tests.test_users import user_env  # noqa: F401 -- pytest fixture

ADMIN = {"X-User-Roles": "admin"}
FORM = {
    "username": "newcomer",
    "firstName": "New",
    "lastName": "Comer",
    "password": "a-long-password-1",
    "email": "new@example.com",
}


@dataclass
class StubSettings:
    """Stands in for the System Settings the SMTP configuration is read from."""

    smtp: SmtpConfig | None

    async def resolve_smtp(self) -> SmtpConfig | None:
        """Return the configured relay, or ``None`` when delivery is off."""
        return self.smtp


@dataclass
class Env:
    """The API client, its database, and the stubbed settings."""

    client: AsyncClient
    engine: AsyncEngine
    settings: StubSettings

    async def create(self, **fields: Any) -> dict[str, Any]:
        """Create a user as an admin and return the response data."""
        response = await self.client.post(
            "/api/v1/users", json={**FORM, **fields}, headers=ADMIN
        )
        data: dict[str, Any] = assert_ok(response, status=201)
        return data

    async def patch(self, user_id: str, **fields: Any) -> dict[str, Any]:
        """Update a user as an admin and return the response data."""
        data: dict[str, Any] = assert_ok(
            await self.client.patch(
                f"/api/v1/users/{user_id}", json=fields, headers=ADMIN
            )
        )
        return data

    async def verified(self, user_id: str) -> bool:
        """Return the user's stored flag."""
        async with AsyncSession(self.engine) as session:
            user = await session.get(User, user_id)
            assert user is not None
            return user.email_verified

    async def mails(self) -> list[OutboundEmail]:
        """Return every queued message, oldest first."""
        async with AsyncSession(self.engine) as session:
            stmt = select(OutboundEmail).order_by(col(OutboundEmail.id))
            return list((await session.exec(stmt)).all())

    async def token(self) -> str:
        """Return the token in the newest queued message."""
        body = (await self.mails())[-1].body
        match = re.search(r"http://a2\.test/verify-email#(\S+)", body)
        assert match, body
        return match.group(1)

    async def redeem(self, token: str) -> Response:
        """Submit a token the way the public page does."""
        return await self.client.post(
            "/api/v1/auth/verify-email", json={"token": token}
        )


@pytest_asyncio.fixture()
async def env(
    user_env: tuple[AsyncClient, AsyncEngine],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[Env, None]:
    """Configure mail delivery; ``user_env`` clears the overrides."""
    monkeypatch.setenv("APP_BASE_URL", "http://a2.test")
    get_settings.cache_clear()
    settings = StubSettings(
        SmtpConfig(
            host="smtp.example.com",
            port=25,
            security=SmtpSecurity.none,
            username=None,
            password=None,
            from_email="a2flow@example.com",
            from_name=None,
        )
    )
    app.dependency_overrides[get_system_settings_service] = lambda: settings
    yield Env(*user_env, settings)


async def test_create_mails_a_link_that_verifies(env: Env) -> None:
    user = await env.create()
    assert user["verificationEmailQueued"] is True
    assert user["emailVerified"] is False
    assert [m.to_email for m in await env.mails()] == ["new@example.com"]
    token = await env.token()
    assert "=" not in token

    assert assert_ok(await env.redeem(token)) is None
    assert await env.verified(user["id"]) is True
    # The same link again, say from a second tap, still reports success.
    assert_ok(await env.redeem(token))


@pytest.mark.parametrize(
    "fields",
    [{"emailVerified": True}, {"serviceAccount": True, "password": None}],
    ids=["vouched-for", "service-account"],
)
async def test_create_skips(env: Env, fields: dict[str, Any]) -> None:
    assert (await env.create(**fields))["verificationEmailQueued"] is False
    assert await env.mails() == []


async def test_create_skips_a_super_admin(env: Env) -> None:
    response = await env.client.post(
        "/api/v1/users", json={**FORM, "roles": ["super_admin"]}
    )
    assert assert_ok(response, status=201)["verificationEmailQueued"] is False
    assert await env.mails() == []


async def test_create_skips_without_smtp(env: Env) -> None:
    env.settings.smtp = None
    assert (await env.create())["verificationEmailQueued"] is False
    assert await env.mails() == []


async def test_create_skips_without_a_base_url(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("APP_BASE_URL")
    get_settings.cache_clear()
    assert (await env.create())["verificationEmailQueued"] is False
    assert await env.mails() == []


async def test_mail_is_queued_under_the_users_tenant(env: Env) -> None:
    await seed_tenant(env.engine, "tenant-other")
    # A super admin who has selected no tenant (no X-Tenant-Id).
    response = await env.client.post(
        "/api/v1/users",
        json={**FORM, "tenantId": "tenant-other"},
        headers={"X-User-Tenant-Id": ""},
    )
    assert assert_ok(response, status=201)["verificationEmailQueued"] is True
    assert [m.tenant_id for m in await env.mails()] == ["tenant-other"]


async def test_address_change_clears_the_flag_and_mails_the_new_address(
    env: Env,
) -> None:
    user = await env.create(emailVerified=True)
    changed = await env.patch(user["id"], email="moved@example.com")
    assert changed["emailVerified"] is False
    assert changed["verificationEmailQueued"] is True
    assert [m.to_email for m in await env.mails()] == ["moved@example.com"]
    assert_ok(await env.redeem(await env.token()))
    assert await env.verified(user["id"]) is True


async def test_address_change_with_explicit_true_is_kept(env: Env) -> None:
    user = await env.create(emailVerified=True)
    changed = await env.patch(user["id"], email="moved@example.com", emailVerified=True)
    assert changed["emailVerified"] is True
    assert changed["verificationEmailQueued"] is False
    assert await env.mails() == []


@pytest.mark.parametrize("verified", [True, False])
async def test_same_address_sends_nothing(env: Env, verified: bool) -> None:
    user = await env.create(emailVerified=verified)
    before = len(await env.mails())
    changed = await env.patch(user["id"], email=user["email"], firstName="Renamed")
    assert changed["emailVerified"] is verified
    assert changed["verificationEmailQueued"] is False
    assert len(await env.mails()) == before


async def test_old_link_fails_after_address_change(env: Env) -> None:
    user = await env.create()
    old = await env.token()
    await env.patch(user["id"], email="moved@example.com")
    assert_err(
        await env.redeem(old), code="INVALID_EMAIL_VERIFICATION_LINK", status=422
    )
    assert await env.verified(user["id"]) is False


async def test_verifying_during_an_address_change_leaves_it_unverified(
    env: Env,
) -> None:
    user_id = (await env.create())["id"]
    async with AsyncSession(env.engine, expire_on_commit=False) as session:
        repo = SqlUserRepository(session)
        # The update has read the user, flag still false, when the link is used.
        loaded = await repo.get(user_id)
        assert loaded is not None and not loaded.email_verified
        assert_ok(await env.redeem(await env.token()))
        await repo.update(
            user_id,
            UserUpdate(email="moved@example.com", email_verified=False),
            user_id=SYSTEM_USER_ID,
        )
    assert await env.verified(user_id) is False


@pytest.mark.parametrize("kind", ["empty", "garbage", "non-ascii", "purpose", "old"])
async def test_bad_tokens(env: Env, kind: str) -> None:
    user = await env.create()
    good = await env.token()
    cipher = get_secret_cipher()
    claims = json.loads(cipher.decrypt(good + "=" * (-len(good) % 4)))
    if kind == "purpose":
        bad = cipher.encrypt(json.dumps({**claims, "purpose": "totp-challenge"}))
    elif kind == "old":
        fernet: Fernet = cipher._primary
        day_ago = int(time.time()) - 24 * 60 * 60 - 60
        bad = fernet.encrypt_at_time(json.dumps(claims).encode(), day_ago).decode()
    else:
        bad = {"empty": "", "garbage": "garbage", "non-ascii": "é"}[kind]
    assert_err(
        await env.redeem(bad), code="INVALID_EMAIL_VERIFICATION_LINK", status=422
    )
    assert await env.verified(user["id"]) is False


async def test_deleted_user_link_fails(env: Env) -> None:
    user = await env.create()
    token = await env.token()
    async with AsyncSession(env.engine) as session:
        row = await session.get(User, user["id"])
        assert row is not None
        row.deleted_at = datetime.now(UTC)
        session.add(row)
        await session.commit()
    assert_err(
        await env.redeem(token), code="INVALID_EMAIL_VERIFICATION_LINK", status=422
    )


async def test_resend(env: Env) -> None:
    user = await env.create()
    url = f"/api/v1/users/{user['id']}/verification-email"
    assert_err(
        await env.client.post(url, headers={"X-User-Roles": "developer"}),
        code="FORBIDDEN",
        status=403,
    )
    assert_err(
        await env.client.post(
            url, headers={**ADMIN, "X-User-Tenant-Id": "tenant-other"}
        ),
        code="NOT_FOUND",
        status=404,
    )
    assert len(await env.mails()) == 1

    assert assert_ok(await env.client.post(url, headers=ADMIN)) is None
    mails = await env.mails()
    assert [m.to_email for m in mails] == ["new@example.com"] * 2
    assert mails[-1].tenant_id == DEFAULT_TEST_TENANT_ID
    assert_ok(await env.redeem(await env.token()))
    assert_err(
        await env.client.post(url, headers=ADMIN), code="INVALID_USER", status=422
    )
