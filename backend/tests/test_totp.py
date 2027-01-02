"""Tests for two-factor (TOTP) sign-in: the algorithm, the login flow, and its settings."""

import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from dependencies.auth import CSRF_COOKIE_NAME, CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from infrastructure import totp
from infrastructure.bootstrap import rotate_master_key
from infrastructure.password import hash_password
from infrastructure.secret_cipher import (
    SecretCipher,
    get_secret_cipher,
    seal,
    unseal,
)
from models.tenant import Tenant
from models.user import Role, User, UserUpdate
from routers.auth import DEVICE_COOKIE_NAME, TOTP_COOKIE_NAME
from tests._cookies import set_cookies
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_users
from tests._services import make_user_service
from tests.conftest import AUTH_PASSWORD, AUTH_USERNAME

# ---------- algorithm ----------

#: RFC 6238 appendix B's SHA-1 key, "12345678901234567890", in base32.
_RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    ("unix_time", "code"),
    [
        (59, "287082"),
        (1111111109, "081804"),
        (1234567890, "005924"),
        (2000000000, "279037"),
    ],
)
def test_codes_match_the_rfc_test_vectors(unix_time: int, code: str) -> None:
    """The six low digits of RFC 6238's eight-digit SHA-1 vectors."""
    assert totp.code_at(_RFC_SECRET, unix_time // totp.STEP_SECONDS) == code
    assert totp.verify(_RFC_SECRET, code, None, now=unix_time) is not None


def test_verify_allows_one_step_of_drift_and_refuses_reuse() -> None:
    now = 1234567890
    step = now // totp.STEP_SECONDS
    previous = totp.code_at(_RFC_SECRET, step - 1)
    assert totp.verify(_RFC_SECRET, previous, None, now=now) == step - 1
    assert (
        totp.verify(_RFC_SECRET, totp.code_at(_RFC_SECRET, step - 2), None, now=now)
        is None
    )
    assert totp.verify(_RFC_SECRET, previous, step - 1, now=now) is None
    assert totp.verify(_RFC_SECRET, "abcdef", None, now=now) is None


def test_provisioning_uri_carries_secret_and_issuer() -> None:
    uri = totp.provisioning_uri("ABC", "alice@acme")
    parts = urlsplit(uri)
    assert (parts.scheme, parts.netloc, parts.path) == (
        "otpauth",
        "totp",
        "/A2Flow:alice@acme",
    )
    assert parse_qs(parts.query) == {"secret": ["ABC"], "issuer": ["A2Flow"]}


def test_normalize_secret_accepts_canonical_and_formatted_base32() -> None:
    generated = totp.generate_secret()
    assert totp.normalize_secret(generated) == generated
    formatted = f"  {generated[:8].lower()} - {generated[8:16]} {generated[16:]}==== \n"
    assert totp.normalize_secret(formatted) == generated
    assert totp.normalize_secret(_RFC_SECRET) == _RFC_SECRET


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "not-base32!@#",
        "GEZDGNBVGY3TQOJQ",  # 10 bytes (< 16-byte minimum)
        "GEZDGNBV=GY3TQOJQGEZDGNBVGY3TQOJQ",  # embedded '='
        "GEZDGNBVGY3TQOJQGEZDGNBVGY3",  # invalid Base32 length (len % 8 == 3)
        "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ1",  # invalid char '1' and length % 8 == 1
        "あいうえおかきくけこさしすせそたちつてとなにぬねの",  # non-ASCII
    ],
)
def test_normalize_secret_rejects_invalid_or_short_values_without_echoing(
    bad: str,
) -> None:
    with pytest.raises(ValueError) as exc_info:
        totp.normalize_secret(bad)
    if bad.strip():
        assert bad not in str(exc_info.value)


# ---------- sign-in ----------


def _now_code(secret: str) -> str:
    return totp.code_at(secret, int(time.time()) // totp.STEP_SECONDS)


async def _password(client: AsyncClient, password: str = AUTH_PASSWORD) -> Response:
    return await client.post(
        "/api/v1/auth/login",
        json={
            "username": AUTH_USERNAME,
            "password": password,
            "tenantName": DEFAULT_TEST_TENANT_ID,
        },
    )


async def _code(client: AsyncClient, code: str, **extra: Any) -> Response:
    return await client.post("/api/v1/auth/login/totp", json={"code": code, **extra})


async def _put_totp(client: AsyncClient, enabled: bool, password: str) -> Response:
    """Turn the signed-in user's two-factor sign-in on or off."""
    return await client.put(
        "/api/v1/auth/totp",
        json={"enabled": enabled, "password": password},
        headers={CSRF_HEADER_NAME: client.cookies.get(CSRF_COOKIE_NAME) or ""},
    )


async def _user(engine: AsyncEngine) -> User:
    async with AsyncSession(engine) as session:
        return (
            await session.exec(select(User).where(User.username == AUTH_USERNAME))
        ).one()


async def _set(
    engine: AsyncEngine, model: type[Any], where: Any, **fields: Any
) -> None:
    async with AsyncSession(engine) as session:
        row = (await session.exec(select(model).where(where))).one()
        for name, value in fields.items():
            setattr(row, name, value)
        session.add(row)
        await session.commit()


async def _enable(engine: AsyncEngine) -> None:
    await _set(engine, User, User.username == AUTH_USERNAME, totp_enabled=True)


async def _enroll(client: AsyncClient) -> str:
    """Sign in through registration and return the secret now registered."""
    challenge = assert_ok(await _password(client))["totpChallenge"]
    assert challenge["mode"] == "enroll"
    assert_ok(await _code(client, _now_code(challenge["secret"])))
    return str(challenge["secret"])


async def test_login_without_totp_is_unchanged(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, _ = auth_client_env
    data = assert_ok(await _password(client))
    assert data["totpChallenge"] is None
    assert data["user"]["totpEnabled"] is False


async def test_enabled_user_registers_an_app_at_first_sign_in(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)

    response = await _password(client)
    data = assert_ok(response)
    assert data["user"] is None
    challenge = data["totpChallenge"]
    assert challenge["mode"] == "enroll"
    assert challenge["otpauthUri"].startswith(
        f"otpauth://totp/A2Flow:{AUTH_USERNAME}@{DEFAULT_TEST_TENANT_ID}?"
    )
    assert SESSION_COOKIE_NAME not in response.cookies
    # Nothing is stored until the first code proves the app holds the secret.
    assert (await _user(engine)).totp_secret is None

    assert_err(await _code(client, "000000"), code="INVALID_TOTP_CODE", status=422)
    user = assert_ok(await _code(client, _now_code(challenge["secret"])))
    assert user["totpEnabled"] is True and user["totpEnrolled"] is True
    assert SESSION_COOKIE_NAME in client.cookies
    assert_ok(await client.get("/api/v1/auth/me"))

    stored = await _user(engine)
    assert (
        stored.totp_secret is not None and challenge["secret"] not in stored.totp_secret
    )
    assert get_secret_cipher().decrypt(stored.totp_secret) == challenge["secret"]


async def test_registered_user_is_asked_for_a_code_and_cannot_reuse_one(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    secret = await _enroll(client)
    client.cookies.clear()

    challenge = assert_ok(await _password(client))["totpChallenge"]
    assert challenge == {"mode": "verify", "otpauthUri": None, "secret": None}
    # The code just used to register is spent.
    used = (await _user(engine)).totp_last_step
    assert used is not None
    assert_err(
        await _code(client, totp.code_at(secret, used)),
        code="INVALID_TOTP_CODE",
        status=422,
    )
    assert_ok(await _code(client, totp.code_at(secret, used + 1)))


async def test_code_without_a_challenge_is_unauthenticated(
    auth_client: AsyncClient,
) -> None:
    assert_err(await _code(auth_client, "123456"), code="UNAUTHENTICATED", status=401)


async def test_expired_challenge_is_unauthenticated(
    auth_client_env: tuple[AsyncClient, AsyncEngine], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    secret = assert_ok(await _password(client))["totpChallenge"]["secret"]
    monkeypatch.setattr("services.auth.TOTP_CHALLENGE_TTL_SECONDS", -1)
    assert_err(
        await _code(client, _now_code(secret)), code="UNAUTHENTICATED", status=401
    )


async def test_old_enrollment_cannot_replace_a_registered_app(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """An enroll challenge dies once another sign-in has registered an app."""
    client, engine = auth_client_env
    await _enable(engine)
    stale = assert_ok(await _password(client))["totpChallenge"]["secret"]
    stale_cookie = client.cookies[TOTP_COOKIE_NAME]
    client.cookies.clear()
    await _enroll(client)
    registered = (await _user(engine)).totp_secret

    client.cookies.clear()
    client.cookies.set(TOTP_COOKIE_NAME, stale_cookie)
    assert_err(
        await _code(client, _now_code(stale)), code="UNAUTHENTICATED", status=401
    )
    assert (await _user(engine)).totp_secret == registered


async def test_wrong_codes_lock_the_account(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """The password attempt and every code attempt count, so guessing stops."""
    client, engine = auth_client_env
    await _enable(engine)
    secret = assert_ok(await _password(client))["totpChallenge"]["secret"]
    for _ in range(4):
        assert_err(await _code(client, "000000"), code="INVALID_TOTP_CODE", status=422)
    assert_err(
        await _code(client, _now_code(secret)),
        code="TOO_MANY_LOGIN_ATTEMPTS",
        status=429,
    )


async def test_tenant_enforcement_challenges_every_password_sign_in(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _set(engine, Tenant, Tenant.id == DEFAULT_TEST_TENANT_ID, require_totp=True)

    await _enroll(client)
    me = assert_ok(await client.get("/api/v1/auth/me"))
    assert me["totpRequiredByTenant"] is True
    assert me["user"]["totpEnabled"] is True

    assert_err(
        await _put_totp(client, False, AUTH_PASSWORD), code="FORBIDDEN", status=403
    )


# ---------- remembered device ----------


async def _remember(client: AsyncClient) -> str:
    """Register an app, remember this browser, and return its device cookie.

    Leaves the client with no cookies.
    """
    challenge = assert_ok(await _password(client))["totpChallenge"]
    response = await _code(client, _now_code(challenge["secret"]), rememberDevice=True)
    assert_ok(response)
    cookie = set_cookies(response)[DEVICE_COOKIE_NAME]
    assert cookie["httponly"] and cookie["max-age"] == "2592000"
    assert cookie["path"] == "/api/v1/auth/login"
    assert cookie["samesite"].lower() == "lax"
    client.cookies.clear()
    return cookie.value


async def _challenged(client: AsyncClient, device_cookie: str) -> bool:
    """Sign in with the password and ``device_cookie``; say if a code is asked for."""
    client.cookies.clear()
    client.cookies.set(DEVICE_COOKIE_NAME, device_cookie)
    data = assert_ok(await _password(client))
    return data["totpChallenge"] is not None


async def test_remembered_device_skips_the_code(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    cookie = await _remember(client)
    assert not await _challenged(client, cookie)
    assert_ok(await client.get("/api/v1/auth/me"))
    # The cookie replaces the code only, never the password.
    assert_err(await _password(client, "wrong"), code="UNAUTHENTICATED", status=401)


async def test_device_is_remembered_only_when_asked(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    await _enroll(client)
    assert DEVICE_COOKIE_NAME not in client.cookies


async def test_unusable_device_cookies_are_ignored(
    auth_client_env: tuple[AsyncClient, AsyncEngine], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    cookie = await _remember(client)
    assert await _challenged(client, "garbage")
    # The challenge cookie is encrypted with the same key.
    assert await _challenged(client, client.cookies[TOTP_COOKIE_NAME])

    payload = unseal("remembered-device", cookie, 60)
    other_user = {**payload, "userId": "someone-else"}
    assert await _challenged(client, seal("remembered-device", other_user))

    monkeypatch.setattr("services.auth.DEVICE_TTL_SECONDS", -1)
    assert await _challenged(client, cookie)


async def test_device_cookie_is_not_a_challenge(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    client.cookies.set(TOTP_COOKIE_NAME, await _remember(client))
    assert_err(await _code(client, "123456"), code="UNAUTHENTICATED", status=401)


@pytest.mark.parametrize("changed", ["password", "totp_secret"])
async def test_new_credentials_forget_the_device(
    auth_client_env: tuple[AsyncClient, AsyncEngine], changed: str
) -> None:
    """A changed password or a newly registered app asks for a code again."""
    client, engine = auth_client_env
    await _enable(engine)
    cookie = await _remember(client)
    value = (
        # A fresh salt: another hash, the same password to sign in with.
        hash_password(AUTH_PASSWORD)
        if changed == "password"
        else get_secret_cipher().encrypt(_RFC_SECRET)
    )
    await _set(engine, User, User.username == AUTH_USERNAME, **{changed: value})
    assert await _challenged(client, cookie)


# ---------- self-service ----------


async def test_user_turns_totp_on_and_off_with_their_password(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    assert_ok(await _password(client))

    assert_err(
        await _put_totp(client, True, "wrong"),
        code="INVALID_CURRENT_PASSWORD",
        status=422,
    )
    user = assert_ok(await _put_totp(client, True, AUTH_PASSWORD))
    assert user["totpEnabled"] is True and user["totpEnrolled"] is False

    client.cookies.clear()
    await _enroll(client)
    user = assert_ok(await _put_totp(client, False, AUTH_PASSWORD))
    assert user["totpEnabled"] is False and user["totpEnrolled"] is False
    assert (await _user(engine)).totp_secret is None


# ---------- admin reset ----------


async def test_admin_turning_totp_off_forgets_the_app(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    await _enable(engine)
    await _enroll(client)

    await seed_users(engine, ["boss"], roles=[Role.admin])
    async with AsyncSession(engine, expire_on_commit=False) as session:
        admin = await session.get(User, "boss")
        assert admin is not None
        target = await _user(engine)
        updated, _ = await make_user_service(session).update(
            target.id,
            UserUpdate(totp_enabled=False),
            acting_user=admin,
            acting_roles=[Role.admin.value],
        )
    assert updated.totp_enabled is False
    assert updated.totp_secret is None and updated.totp_last_step is None


async def test_self_service_patch_cannot_change_totp(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = auth_client_env
    user = assert_ok(await _password(client))["user"]
    csrf = client.cookies.get(CSRF_COOKIE_NAME)
    assert csrf is not None
    assert_err(
        await client.patch(
            f"/api/v1/users/{user['id']}",
            json={"totpEnabled": True},
            headers={CSRF_HEADER_NAME: csrf},
        ),
        code="FORBIDDEN",
        status=403,
    )
    assert (await _user(engine)).totp_enabled is False


# ---------- key rotation ----------


async def test_rotate_master_key_rewraps_totp_secrets(
    auth_client_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    _, engine = auth_client_env
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    await _set(
        engine,
        User,
        User.username == AUTH_USERNAME,
        totp_secret=SecretCipher(old_key).encrypt(_RFC_SECRET),
    )
    async with AsyncSession(engine) as session:
        assert await rotate_master_key(session, SecretCipher(new_key, [old_key])) >= 1
    stored = (await _user(engine)).totp_secret
    assert stored is not None
    assert SecretCipher(new_key).decrypt(stored) == _RFC_SECRET
