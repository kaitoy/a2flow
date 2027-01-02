"""Tests for the startup bootstrap helpers in ``infrastructure.bootstrap``.

Covers :func:`seed_root_user` (the platform-wide super_admin, ``username="root"``)
and :func:`seed_default_tenant_and_admin_user` (the seeded ``Default`` tenant
plus its tenant-scoped ``admin`` user): each honours its own environment
variable (``ROOT_PASSWORD`` / ``ADMIN_PASSWORD``) or generates and logs a
random password exactly once when unset, and each is independently
idempotent. Also covers the ordering contract between the two — ``root`` must
be seeded first, or its "any real user exists" skip check would wrongly fire
once the Default-tenant admin exists.

Also covers :func:`apply_system_settings_env_overrides`: applying whichever
``APP_BASE_URL``/``SMTP_*`` environment variables are set onto the singleton
system-settings row on every startup, leaving unset fields (and, on any
validation failure, the whole row) untouched.
"""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import get_args

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure import totp
from infrastructure.bootstrap import (
    apply_system_settings_env_overrides,
    rotate_master_key,
    seed_default_tenant_and_admin_user,
    seed_root_user,
    seed_system_settings,
    seed_system_user,
)
from infrastructure.password import verify_password
from infrastructure.secret_cipher import SecretCipher, get_secret_cipher
from models.constraints import Password
from models.system_settings import SYSTEM_SETTINGS_ID, SystemSettings
from models.tenant import Tenant
from models.user import SYSTEM_USER_ID, Role, User
from repositories.auth_session import SqlAuthSessionRepository
from repositories.exceptions import InvalidTotpCodeError, NotFoundError
from repositories.login_failure import SqlLoginFailureRepository
from repositories.tenant import SqlTenantRepository
from repositories.user import SqlUserRepository
from services.auth import AuthService, TotpChallenge
from tests._engine import make_sqlite_engine, make_test_engine

_PASSWORD_CONSTRAINTS = get_args(Password)[1]

_BOOTSTRAP_LOGGER = "infrastructure.bootstrap"


async def _fresh_seeded_engine(*, independent: bool = False) -> AsyncEngine:
    """Create a throwaway engine with the schema and system user seeded.

    Args:
        independent: Force a private SQLite database even when the suite is
            running against PostgreSQL, where every engine otherwise shares
            this process's one schema and the newer one empties it. Only for
            the rare test that needs two *live*, unrelated databases at once;
            what such a test asserts (see
            :func:`test_seed_root_user_two_fresh_databases_get_different_passwords`)
            has to be dialect-independent, or forcing the dialect would make it
            a weaker test than it looks.

    Returns:
        An engine over an empty database holding only the system user.
    """
    mem_engine = await (make_sqlite_engine() if independent else make_test_engine())
    async with AsyncSession(mem_engine) as session:
        await seed_system_user(session)
    return mem_engine


@pytest_asyncio.fixture()
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    """Provide a throwaway engine with the schema and system user seeded."""
    mem_engine = await _fresh_seeded_engine()
    try:
        yield mem_engine
    finally:
        await mem_engine.dispose()


@pytest_asyncio.fixture()
async def settings_engine(engine: AsyncEngine) -> AsyncEngine:
    """The shared ``engine`` fixture, with the system_settings row also seeded."""
    async with AsyncSession(engine) as session:
        await seed_system_settings(session)
    return engine


async def _real_users(session: AsyncSession) -> list[User]:
    """Return all non-system users currently persisted."""
    stmt = select(User).where(col(User.id) != SYSTEM_USER_ID)
    return list((await session.exec(stmt)).all())


async def _seed_with_generated_password(
    engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
    seed: Callable[[AsyncSession], Awaitable[None]],
) -> str:
    """Run ``seed`` and return the password generated for the log."""
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed(session)
    record = caplog.records[-1]
    assert isinstance(record.args, tuple)
    password = record.args[0]
    assert isinstance(password, str)
    return password


# ---------- seed_root_user ----------


async def test_seed_root_user_creates_root(engine: AsyncEngine) -> None:
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
    assert len(users) == 1
    assert users[0].username == "root"
    assert users[0].enabled is True
    assert users[0].created_by == SYSTEM_USER_ID


async def test_seed_root_user_grants_super_admin_role(engine: AsyncEngine) -> None:
    """The seeded root user holds super_admin so it can manage users and roles."""
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert root.roles == [Role.super_admin.value]
    assert root.tenant_id is None


async def test_seed_root_user_honours_env_password(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ROOT_PASSWORD", "super-secret-pw")
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed_root_user(session)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert verify_password("super-secret-pw", root.password)
    assert caplog.records == []


async def test_seed_root_user_generates_random_password_when_unset(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ROOT_PASSWORD", raising=False)
    password = await _seed_with_generated_password(engine, caplog, seed_root_user)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert verify_password(password, root.password)
    assert "ROOT_PASSWORD not set" in caplog.records[-1].getMessage()


async def test_seed_root_user_generated_password_meets_length_bounds(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ROOT_PASSWORD", raising=False)
    password = await _seed_with_generated_password(engine, caplog, seed_root_user)
    assert _PASSWORD_CONSTRAINTS.min_length <= len(password)
    assert len(password) <= _PASSWORD_CONSTRAINTS.max_length


async def test_seed_root_user_two_fresh_databases_get_different_passwords(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("ROOT_PASSWORD", raising=False)
    engine_a = await _fresh_seeded_engine(independent=True)
    engine_b = await _fresh_seeded_engine(independent=True)
    try:
        password_a = await _seed_with_generated_password(
            engine_a, caplog, seed_root_user
        )
        caplog.clear()
        password_b = await _seed_with_generated_password(
            engine_b, caplog, seed_root_user
        )
    finally:
        await engine_a.dispose()
        await engine_b.dispose()
    assert password_a != password_b


async def test_seed_root_user_logs_generated_password_only_once(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ROOT_PASSWORD", raising=False)
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed_root_user(session)
            await seed_root_user(session)
    assert len(caplog.records) == 1


async def test_seed_root_user_is_idempotent(engine: AsyncEngine) -> None:
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
    assert len(users) == 1


async def test_seed_root_user_skips_when_real_user_exists(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        session.add(
            User(
                id="alice",
                username="alice",
                first_name="Alice",
                last_name="Smith",
                password="hash",
                email="alice@example.com",
                roles=[Role.super_admin.value],
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
    assert len(users) == 1
    assert users[0].username == "alice"


async def test_seed_root_user_leaves_totp_disabled_when_secret_unset(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ROOT_TOTP_SECRET", raising=False)
    monkeypatch.setenv("ROOT_PASSWORD", "super-secret-pw")
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert root.totp_enabled is False
    assert root.totp_secret is None
    assert root.totp_last_step is None


async def test_seed_root_user_enables_and_encrypts_totp_when_secret_set(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw_secret = "gezd gnbv-gy3t qojq gezd gnbv gy3t qojq"
    canonical = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    monkeypatch.setenv("ROOT_PASSWORD", "super-secret-pw")
    monkeypatch.setenv("ROOT_TOTP_SECRET", raw_secret)
    with caplog.at_level(logging.DEBUG, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed_root_user(session)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert root.totp_enabled is True
    assert root.totp_secret is not None
    assert root.totp_secret != canonical
    assert get_secret_cipher().decrypt(root.totp_secret) == canonical
    assert root.totp_last_step is None
    assert all(
        canonical not in record.getMessage() and raw_secret not in record.getMessage()
        for record in caplog.records
    )


async def test_seed_root_user_does_not_overwrite_existing_root_totp(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ROOT_PASSWORD", "super-secret-pw")
    monkeypatch.delenv("ROOT_TOTP_SECRET", raising=False)
    async with AsyncSession(engine) as session:
        await seed_root_user(session)

    monkeypatch.setenv("ROOT_TOTP_SECRET", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
    get_settings.cache_clear()
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        root = (await _real_users(session))[0]
    assert root.totp_enabled is False
    assert root.totp_secret is None


async def test_seeded_root_with_totp_secret_signs_in_with_verify_challenge(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    monkeypatch.setenv("ROOT_PASSWORD", "super-secret-pw")
    monkeypatch.setenv("ROOT_TOTP_SECRET", secret)
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        auth = AuthService(
            SqlUserRepository(session),
            SqlAuthSessionRepository(session),
            SqlTenantRepository(session),
            SqlLoginFailureRepository(session),
        )
        challenge = await auth.login("root", "super-secret-pw")
        assert isinstance(challenge, TotpChallenge)
        assert challenge.secret is None
        assert challenge.otpauth_uri is None
        code = totp.code_at(secret, int(time.time()) // totp.STEP_SECONDS)
        wrong_code = "000001" if code == "000000" else "000000"
        with pytest.raises(InvalidTotpCodeError):
            await auth.complete_totp_login(challenge.cookie, wrong_code)
        result = await auth.complete_totp_login(challenge.cookie, code)
        assert result.user.username == "root"


# ---------- seed_default_tenant_and_admin_user ----------


async def _default_tenant(session: AsyncSession) -> Tenant | None:
    stmt = select(Tenant).where(col(Tenant.name) == "default")
    return (await session.exec(stmt)).first()


async def test_seed_default_tenant_and_admin_user_creates_tenant(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        tenant = await _default_tenant(session)
    assert tenant is not None
    assert tenant.display_name == "Default"
    assert tenant.enabled is True
    assert tenant.created_by == SYSTEM_USER_ID


async def test_seed_default_tenant_and_admin_user_creates_admin(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
        tenant = await _default_tenant(session)
    assert tenant is not None
    assert len(users) == 1
    assert users[0].username == "admin"
    assert users[0].roles == [Role.admin.value]
    assert users[0].tenant_id == tenant.id


async def test_seed_default_tenant_and_admin_user_honours_env_password(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "super-secret-pw")
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        admin = (await _real_users(session))[0]
    assert verify_password("super-secret-pw", admin.password)
    # Filtered by logger name: creating the tenant generates its data key, and
    # the first use of the master key in a process may log a key-file warning.
    assert [r for r in caplog.records if r.name == _BOOTSTRAP_LOGGER] == []


async def test_seed_default_tenant_and_admin_user_generates_random_password_when_unset(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    password = await _seed_with_generated_password(
        engine, caplog, seed_default_tenant_and_admin_user
    )
    async with AsyncSession(engine) as session:
        admin = (await _real_users(session))[0]
    assert verify_password(password, admin.password)
    assert "ADMIN_PASSWORD not set" in caplog.records[-1].getMessage()


async def test_seed_default_tenant_and_admin_user_logs_generated_password_only_once(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(engine) as session:
            await seed_default_tenant_and_admin_user(session)
            await seed_default_tenant_and_admin_user(session)
    # Filtered by logger name, for the same reason as the test above.
    assert len([r for r in caplog.records if r.name == _BOOTSTRAP_LOGGER]) == 1


async def test_seed_default_tenant_and_admin_user_is_idempotent(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        await seed_default_tenant_and_admin_user(session)
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
        stmt = select(Tenant).where(col(Tenant.name) == "default")
        tenants = list((await session.exec(stmt)).all())
    assert len(users) == 1
    assert len(tenants) == 1


async def test_seed_default_tenant_and_admin_user_reuses_preexisting_tenant(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        session.add(
            Tenant(
                id="preexisting-default",
                display_name="Default",
                name="default",
                enabled=True,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        stmt = select(Tenant).where(col(Tenant.name) == "default")
        tenants = list((await session.exec(stmt)).all())
        users = await _real_users(session)
    assert len(tenants) == 1
    assert tenants[0].id == "preexisting-default"
    assert users[0].tenant_id == "preexisting-default"


async def test_seed_default_tenant_and_admin_user_creates_new_admin_alongside_legacy_platform_admin(
    engine: AsyncEngine,
) -> None:
    """A pre-existing platform-scoped 'admin' does not block the tenant-scoped one.

    Simulates upgrading a deployment that ran the old single-seed bootstrap
    (a platform-scoped, ``tenant_id IS NULL`` legacy super_admin 'admin'):
    the admin-seed check is scoped to the Default tenant's id, so the legacy
    user is left completely untouched and a *new*, Default-tenant-scoped
    'admin' is created alongside it.
    """
    async with AsyncSession(engine) as session:
        session.add(
            User(
                id="legacy-admin",
                username="admin",
                first_name="Admin",
                last_name="User",
                password="hash",
                email="admin@example.com",
                roles=[Role.super_admin.value],
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        tenant = await _default_tenant(session)
        users = await _real_users(session)
    assert tenant is not None
    assert len(users) == 2
    legacy = next(u for u in users if u.id == "legacy-admin")
    assert legacy.roles == [Role.super_admin.value]
    assert legacy.tenant_id is None
    new_admin = next(u for u in users if u.id != "legacy-admin")
    assert new_admin.username == "admin"
    assert new_admin.roles == [Role.admin.value]
    assert new_admin.tenant_id == tenant.id


async def test_seed_default_tenant_and_admin_user_skips_when_admin_already_in_default_tenant(
    engine: AsyncEngine,
) -> None:
    """The admin-seed skip check is scoped to the Default tenant, not global."""
    async with AsyncSession(engine) as session:
        tenant = Tenant(
            display_name="Default",
            name="default",
            enabled=True,
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        )
        tenant_id = tenant.id
        session.add(tenant)
        await session.commit()
        session.add(
            User(
                id="existing-tenant-admin",
                username="admin",
                first_name="Admin",
                last_name="User",
                password="hash",
                email="admin@example.com",
                roles=[Role.admin.value],
                tenant_id=tenant_id,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
    assert len(users) == 1
    assert users[0].id == "existing-tenant-admin"


# ---------- ordering contract between seed_root_user and seed_default_tenant_and_admin_user ----------


async def test_seed_root_user_then_default_tenant_admin_user_together(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as session:
        await seed_root_user(session)
        await seed_default_tenant_and_admin_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
        tenant = await _default_tenant(session)
    assert tenant is not None
    usernames = {user.username for user in users}
    assert usernames == {"root", "admin"}
    root = next(user for user in users if user.username == "root")
    admin = next(user for user in users if user.username == "admin")
    assert root.roles == [Role.super_admin.value]
    assert root.tenant_id is None
    assert admin.roles == [Role.admin.value]
    assert admin.tenant_id == tenant.id


async def test_seed_default_tenant_admin_user_before_root_user_prevents_root(
    engine: AsyncEngine,
) -> None:
    """Regression guard for the ordering contract: root must be seeded first.

    If the Default-tenant admin were seeded before root, it would count as
    the "real user" that makes ``seed_root_user``'s skip check fire, and
    root would never be created.
    """
    async with AsyncSession(engine) as session:
        await seed_default_tenant_and_admin_user(session)
        await seed_root_user(session)
    async with AsyncSession(engine) as session:
        users = await _real_users(session)
    usernames = {user.username for user in users}
    assert usernames == {"admin"}
    assert "root" not in usernames


# ---------- apply_system_settings_env_overrides ----------


async def _settings_row(engine: AsyncEngine) -> SystemSettings:
    async with AsyncSession(engine) as session:
        row = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
    assert row is not None
    return row


@pytest.fixture(autouse=True)
def _blank_system_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force every ``SMTP_*`` and ``SYSTEM_DEFAULT_LLM_*`` env var blank before each test below.

    ``config.get_settings`` always reads real ``os.environ`` regardless of
    the conftest-level ``_reset_settings_cache`` fixture blocking
    ``Settings``'s ``env_file`` — and ``main.py``'s module-level
    ``load_dotenv()`` call writes ``backend/.env``'s contents straight into
    ``os.environ`` the first time anything in the same pytest-xdist worker
    imports ``main`` (e.g. a router test's ``TestClient`` fixture), which
    then persists for the rest of that worker's test run. Without this, a
    developer with real SMTP credentials configured in their local
    ``backend/.env`` would see these tests fail depending on test order.
    A blank value is treated as unset by :class:`config.Settings`'s own
    validator, so this only establishes a clean baseline; each test below
    still layers its own ``monkeypatch.setenv(...)`` calls on top for the
    fields it cares about.
    """
    for name in (
        "SMTP_ENABLED",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_SECURITY",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM_EMAIL",
        "SMTP_FROM_NAME",
        "SYSTEM_DEFAULT_LLM_MODEL",
        "SYSTEM_DEFAULT_LLM_API_KEY",
        "DEFAULT_TENANT_LLM_MODE",
        "MAX_TENANTS",
        "CAPTCHA_PROVIDER",
        "CAPTCHA_SITE_KEY",
        "CAPTCHA_SECRET_KEY",
        "CAPTCHA_PROJECT_ID",
        "CAPTCHA_RECAPTCHA_MODE",
        "CAPTCHA_MIN_SCORE",
    ):
        monkeypatch.setenv(name, "")


async def test_apply_system_settings_env_overrides_does_nothing_when_unset(
    settings_engine: AsyncEngine,
) -> None:
    async with AsyncSession(settings_engine) as session:
        await apply_system_settings_env_overrides(session)
    row = await _settings_row(settings_engine)
    assert row.smtp_enabled is False
    assert row.smtp_host is None
    assert row.smtp_port == 587


async def test_apply_system_settings_env_overrides_applies_a_full_valid_configuration(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("SMTP_SECURITY", "starttls")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "a2flow@example.com")
    monkeypatch.setenv("SMTP_FROM_NAME", "A2Flow")
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "hunter2hunter2")

    async with AsyncSession(settings_engine) as session:
        await apply_system_settings_env_overrides(session)

    row = await _settings_row(settings_engine)
    assert row.smtp_enabled is True
    assert row.smtp_host == "smtp.example.com"
    assert row.smtp_port == 2525
    assert row.smtp_from_email == "a2flow@example.com"
    assert row.smtp_from_name == "A2Flow"
    assert row.smtp_username == "mailer"
    assert row.smtp_password is not None
    assert row.smtp_password != "hunter2hunter2"
    assert get_secret_cipher().decrypt(row.smtp_password) == "hunter2hunter2"
    assert row.updated_by == SYSTEM_USER_ID


async def test_apply_system_settings_env_overrides_skips_on_unusable_configuration(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SMTP_ENABLED", "true")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "a2flow@example.com")
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(settings_engine) as session:
            await apply_system_settings_env_overrides(session)
    row = await _settings_row(settings_engine)
    assert row.smtp_enabled is False
    assert row.smtp_host is None
    # Filtered by logger name: get_secret_cipher() may also log its own
    # one-time "generated a new secret encryption key" WARNING on this
    # worker's first use, which is unrelated to this function's own warning.
    bootstrap_records = [r for r in caplog.records if r.name == _BOOTSTRAP_LOGGER]
    assert len(bootstrap_records) == 1
    assert "smtpHost" in bootstrap_records[0].getMessage()


async def test_apply_system_settings_env_overrides_applies_partial_config_without_enabling(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    async with AsyncSession(settings_engine) as session:
        await apply_system_settings_env_overrides(session)
    row = await _settings_row(settings_engine)
    assert row.smtp_host == "smtp.example.com"
    assert row.smtp_enabled is False


async def test_apply_system_settings_env_overrides_skips_on_invalid_port(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SMTP_PORT", "70000")
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(settings_engine) as session:
            await apply_system_settings_env_overrides(session)
    row = await _settings_row(settings_engine)
    assert row.smtp_port == 587
    assert "smtp_port" in caplog.records[-1].getMessage()


async def test_apply_system_settings_env_overrides_never_logs_the_password(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-value")
    monkeypatch.setenv("SMTP_PORT", "70000")  # forces the whole apply to fail
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        async with AsyncSession(settings_engine) as session:
            await apply_system_settings_env_overrides(session)
    assert "super-secret-value" not in caplog.text


async def test_apply_system_settings_env_overrides_is_idempotent_across_reboots(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "a2flow@example.com")
    async with AsyncSession(settings_engine) as session:
        await apply_system_settings_env_overrides(session)
        await apply_system_settings_env_overrides(session)
    row = await _settings_row(settings_engine)
    assert row.smtp_enabled is True
    assert row.smtp_host == "smtp.example.com"


async def test_apply_system_settings_env_overrides_requires_the_row_to_exist(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    async with AsyncSession(engine) as session:  # note: settings row NOT seeded
        with pytest.raises(NotFoundError):
            await apply_system_settings_env_overrides(session)


# ---------- apply_system_settings_env_overrides: SYSTEM_DEFAULT_LLM_* ----------


async def _boot(engine: AsyncEngine) -> None:
    # ``get_settings`` caches, so a variable changed since the last "boot" is
    # only seen after the cache is dropped -- which is what a restart does.
    get_settings.cache_clear()
    async with AsyncSession(engine) as session:
        await apply_system_settings_env_overrides(session)


async def test_llm_env_does_nothing_when_unset(settings_engine: AsyncEngine) -> None:
    await _boot(settings_engine)
    row = await _settings_row(settings_engine)
    assert row.llm_model is None
    assert row.llm_api_key is None


async def test_llm_env_loads_the_model_and_an_encrypted_key(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "litellm:openai/gpt-6.2-sol")
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "sk-from-env")

    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.llm_model == "litellm:openai/gpt-6.2-sol"
    assert row.llm_api_key is not None
    assert row.llm_api_key != "sk-from-env"
    assert get_secret_cipher().decrypt(row.llm_api_key) == "sk-from-env"
    assert row.updated_by == SYSTEM_USER_ID


async def test_llm_env_overwrites_a_value_saved_since_on_every_restart(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Like ``SMTP_*``: a set variable wins over the screen at the next restart,
    so rotating it is enough to rotate the stored key."""
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "gemini-helium")
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "sk-from-env")
    await _boot(settings_engine)
    async with AsyncSession(settings_engine) as session:
        row = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert row is not None
        row.llm_model = "litellm:anthropic/claude-sonnet-5-6"
        session.add(row)
        await session.commit()

    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "sk-rotated")
    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.llm_model == "gemini-helium"
    assert row.llm_api_key is not None
    assert get_secret_cipher().decrypt(row.llm_api_key) == "sk-rotated"


async def test_llm_env_leaves_a_field_alone_while_its_variable_is_unset(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "gemini-helium")
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "sk-from-env")
    await _boot(settings_engine)

    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "litellm:openai/gpt-6.2-sol")
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "")
    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.llm_model == "litellm:openai/gpt-6.2-sol"
    assert row.llm_api_key is not None
    assert get_secret_cipher().decrypt(row.llm_api_key) == "sk-from-env"


async def test_llm_env_skips_an_invalid_value_without_logging_the_key(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "m" * 500)
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_API_KEY", "super-secret-key")

    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.llm_model is None
    assert row.llm_api_key is None
    assert "SYSTEM_DEFAULT_LLM_*" in caplog.text
    assert "llm_model" in caplog.text
    assert "super-secret-key" not in caplog.text


async def test_a_bad_smtp_variable_does_not_hold_back_the_llm(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_PORT", "99999")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SYSTEM_DEFAULT_LLM_MODEL", "gemini-helium")

    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.smtp_host is None
    assert row.llm_model == "gemini-helium"


# ---------- apply_system_settings_env_overrides: DEFAULT_TENANT_LLM_MODE / MAX_TENANTS ----------


async def test_default_tenant_llm_mode_and_max_tenants_env_apply_and_overwrite(
    settings_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_TENANT_LLM_MODE", "tenant_admin")
    monkeypatch.setenv("MAX_TENANTS", "50")

    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.default_tenant_llm_mode == "tenant_admin"
    assert row.max_tenants == 50
    assert row.updated_by == SYSTEM_USER_ID

    # Blank / unset on a later restart leaves the stored values untouched.
    monkeypatch.setenv("DEFAULT_TENANT_LLM_MODE", "")
    monkeypatch.setenv("MAX_TENANTS", "")
    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.default_tenant_llm_mode == "tenant_admin"
    assert row.max_tenants == 50


async def test_invalid_default_tenant_llm_mode_logs_warning_without_holding_back_max_tenants(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("DEFAULT_TENANT_LLM_MODE", "not_a_mode")
    monkeypatch.setenv("MAX_TENANTS", "25")

    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.default_tenant_llm_mode == "system_default"
    assert row.max_tenants == 25
    assert "DEFAULT_TENANT_LLM_MODE" in caplog.text
    assert "default_tenant_llm_mode" in caplog.text


async def test_invalid_max_tenants_logs_warning_without_holding_back_llm_mode(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("MAX_TENANTS", "0")
    monkeypatch.setenv("DEFAULT_TENANT_LLM_MODE", "tenant_admin")

    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.max_tenants is None
    assert row.default_tenant_llm_mode == "tenant_admin"
    assert "MAX_TENANTS" in caplog.text
    assert "max_tenants" in caplog.text


# ---------- master key rotation ----------


async def test_rotate_master_key_rewraps_what_the_old_key_protects(
    engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    old = SecretCipher(old_key)
    rotating = SecretCipher(new_key, [old_key])
    new_only = SecretCipher(new_key)
    data_key = Fernet.generate_key().decode()
    async with AsyncSession(engine) as session:
        await seed_system_settings(session)
        settings = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert settings is not None
        settings.smtp_password = old.encrypt("hunter2hunter2")
        # Under neither key: reported and left alone, not a startup failure.
        settings.llm_api_key = SecretCipher(Fernet.generate_key()).encrypt("sk")
        unreadable = settings.llm_api_key
        session.add(settings)
        session.add(
            Tenant(
                id="t-rot",
                name="t-rot",
                display_name="Rotated",
                data_key=old.encrypt(data_key),
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()

        with caplog.at_level(logging.ERROR, logger="infrastructure.bootstrap"):
            assert await rotate_master_key(session, rotating) == 2
        assert "platform LLM API key does not decrypt" in caplog.text

        tenant = await session.get(Tenant, "t-rot")
        settings = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert tenant is not None and settings is not None
        assert new_only.decrypt(tenant.data_key) == data_key
        assert settings.smtp_password is not None
        assert new_only.decrypt(settings.smtp_password) == "hunter2hunter2"
        assert settings.llm_api_key == unreadable

        # Everything is under the new key now, so a restart rewrites nothing.
        assert await rotate_master_key(session, rotating) == 0


async def test_rotate_master_key_does_nothing_without_fallbacks(
    engine: AsyncEngine,
) -> None:
    old = SecretCipher(Fernet.generate_key())
    async with AsyncSession(engine) as session:
        session.add(
            Tenant(
                id="t-keep",
                name="t-keep",
                display_name="Kept",
                data_key=old.encrypt(Fernet.generate_key().decode()),
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await session.commit()

        assert (
            await rotate_master_key(session, SecretCipher(Fernet.generate_key())) == 0
        )


# ---------- apply_system_settings_env_overrides: CAPTCHA_* ----------


async def test_apply_system_settings_env_overrides_applies_captcha_group(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("CAPTCHA_PROVIDER", "turnstile")
    monkeypatch.setenv("CAPTCHA_SITE_KEY", "ts-site-key")
    monkeypatch.setenv("CAPTCHA_SECRET_KEY", "ts-secret-value")

    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.captcha_provider == "turnstile"
    assert row.captcha_site_key == "ts-site-key"
    assert row.captcha_secret_key is not None
    assert row.captcha_secret_key != "ts-secret-value"
    assert get_secret_cipher().decrypt(row.captcha_secret_key) == "ts-secret-value"
    original_ciphertext = row.captcha_secret_key

    # Blank CAPTCHA_* vars leave stored settings untouched.
    monkeypatch.setenv("CAPTCHA_PROVIDER", "")
    monkeypatch.setenv("CAPTCHA_SITE_KEY", "")
    monkeypatch.setenv("CAPTCHA_SECRET_KEY", "")
    monkeypatch.setenv("CAPTCHA_PROJECT_ID", "")
    monkeypatch.setenv("CAPTCHA_RECAPTCHA_MODE", "")
    monkeypatch.setenv("CAPTCHA_MIN_SCORE", "")
    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.captcha_provider == "turnstile"
    assert row.captcha_site_key == "ts-site-key"
    assert row.captcha_secret_key == original_ciphertext

    # Invalid CAPTCHA_MIN_SCORE logs warning without secret and keeps other groups working.
    monkeypatch.setenv("CAPTCHA_SECRET_KEY", "never-log-this-captcha-secret")
    monkeypatch.setenv("CAPTCHA_MIN_SCORE", "2.0")
    monkeypatch.setenv("MAX_TENANTS", "42")
    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.captcha_secret_key == original_ciphertext
    assert row.captcha_min_score == 0.5
    assert row.max_tenants == 42
    assert "CAPTCHA_*" in caplog.text
    assert "captcha_min_score" in caplog.text
    assert "never-log-this-captcha-secret" not in caplog.text

    # Zero is a valid lower bound and must be applied, not treated as unset.
    monkeypatch.setenv("CAPTCHA_SECRET_KEY", "")
    monkeypatch.setenv("CAPTCHA_MIN_SCORE", "0.0")
    await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.captcha_min_score == 0.0


async def test_apply_system_settings_env_overrides_warns_and_skips_non_numeric_captcha_min_score(
    settings_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("CAPTCHA_PROVIDER", "recaptcha_enterprise")
    monkeypatch.setenv("CAPTCHA_SITE_KEY", "rc-site")
    monkeypatch.setenv("CAPTCHA_SECRET_KEY", "never-log-non-numeric-secret")
    monkeypatch.setenv("CAPTCHA_PROJECT_ID", "rc-project")
    monkeypatch.setenv("CAPTCHA_MIN_SCORE", "abc")
    monkeypatch.setenv("MAX_TENANTS", "17")

    with caplog.at_level(logging.WARNING, logger=_BOOTSTRAP_LOGGER):
        await _boot(settings_engine)

    row = await _settings_row(settings_engine)
    assert row.captcha_provider == "none"
    assert row.captcha_site_key is None
    assert row.captcha_secret_key is None
    assert row.captcha_min_score == 0.5
    assert row.max_tenants == 17
    assert "CAPTCHA_*" in caplog.text
    assert "captcha_min_score" in caplog.text
    assert "never-log-non-numeric-secret" not in caplog.text


async def test_rotate_master_key_reencrypts_captcha_secret_key(
    engine: AsyncEngine,
) -> None:
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    old = SecretCipher(old_key)
    rotating = SecretCipher(new_key, [old_key])
    new_only = SecretCipher(new_key)

    async with AsyncSession(engine) as session:
        await seed_system_settings(session)
        settings = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert settings is not None
        settings.captcha_secret_key = old.encrypt("captcha-secret-under-old-key")
        session.add(settings)
        await session.commit()

        assert await rotate_master_key(session, rotating) == 1

        settings = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert settings is not None
        assert settings.captcha_secret_key is not None
        assert (
            new_only.decrypt(settings.captcha_secret_key)
            == "captcha-secret-under-old-key"
        )
        assert await rotate_master_key(session, rotating) == 0
