"""Tests for the super-admin-only system settings routes.

Cover the three things that are easy to get wrong here: the role gate (these
settings are platform infrastructure, so no ``admin`` carve-out), the write-only
handling of ``smtpPassword``, and the merged-result validation that stops
delivery from being switched on with nothing to send through.
"""

from collections.abc import AsyncGenerator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.bootstrap import seed_system_settings, seed_system_user
from infrastructure.email_sender import SmtpConfig
from models.system_settings import SYSTEM_SETTINGS_ID, SystemSettings
from models.user import SYSTEM_USER_ID
from tests._engine import make_test_engine
from tests._envelope import assert_err, assert_ok
from tests.conftest import _install_auth_overrides

_PATH = "/api/v1/system-settings"
_TEST_PATH = f"{_PATH}/smtp/test"

#: A complete, valid configuration used by the tests that need one stored.
_ENABLED_BODY = {
    "smtpEnabled": True,
    "smtpHost": "smtp.example.com",
    "smtpPort": 2525,
    "smtpSecurity": "starttls",
    "smtpFromEmail": "a2flow@example.com",
}


class _RecordingSender:
    """Stand-in for :class:`~infrastructure.email_sender.SmtpEmailSender`.

    Records every send instead of opening a socket, and can be told to fail so
    the 502 path is exercised without a real relay.
    """

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.error: Exception | None = None

    async def send(
        self, config: SmtpConfig, *, to: str, subject: str, body: str
    ) -> None:
        """Record the message, or raise the configured failure."""
        if self.error is not None:
            raise self.error
        self.sent.append({"config": config, "to": to, "subject": subject, "body": body})


@pytest.fixture()
def sender() -> _RecordingSender:
    """Return the recording sender installed by the ``settings_client`` fixture."""
    return _RecordingSender()


@pytest_asyncio.fixture()
async def settings_client(
    sender: _RecordingSender,
) -> AsyncGenerator[AsyncClient, None]:
    """Client bound to a throwaway database with the settings row seeded."""
    from dependencies.singletons import get_email_sender
    from infrastructure.database import get_session
    from main import app
    from models.system_settings import SystemSettings as _SystemSettings  # noqa: F401
    from models.user import User as _User  # noqa: F401 — registers model

    mem_engine = await make_test_engine()
    async with AsyncSession(mem_engine) as session:
        await seed_system_user(session)
        await seed_system_settings(session)

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSession(mem_engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_email_sender] = lambda: sender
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
        await mem_engine.dispose()


# ---------- authorization ----------


@pytest.mark.parametrize("role", ["admin", "developer", "requester", "approver", ""])
async def test_get_is_forbidden_without_super_admin(
    settings_client: AsyncClient, role: str
) -> None:
    assert_err(
        await settings_client.get(_PATH, headers={"X-User-Roles": role}),
        code="FORBIDDEN",
        status=403,
    )


@pytest.mark.parametrize("role", ["admin", "developer", "requester"])
async def test_patch_is_forbidden_without_super_admin(
    settings_client: AsyncClient, role: str
) -> None:
    assert_err(
        await settings_client.patch(
            _PATH, json={"smtpHost": "relay"}, headers={"X-User-Roles": role}
        ),
        code="FORBIDDEN",
        status=403,
    )


async def test_test_send_is_forbidden_without_super_admin(
    settings_client: AsyncClient,
) -> None:
    assert_err(
        await settings_client.post(_TEST_PATH, headers={"X-User-Roles": "admin"}),
        code="FORBIDDEN",
        status=403,
    )


async def test_get_works_for_a_platform_scoped_caller_without_a_tenant_header(
    settings_client: AsyncClient,
) -> None:
    """A super admin carries no tenant; these routes must not require one."""
    body = assert_ok(await settings_client.get(_PATH, headers={"X-User-Tenant-Id": ""}))
    assert body["smtpEnabled"] is False


# ---------- read ----------


async def test_get_returns_seeded_defaults(settings_client: AsyncClient) -> None:
    body = assert_ok(await settings_client.get(_PATH))
    assert body["smtpEnabled"] is False
    assert body["smtpPort"] == 587
    assert body["smtpSecurity"] == "starttls"
    assert body["smtpHost"] is None
    assert body["smtpPasswordSet"] is False


async def test_default_tenant_llm_mode_starts_on_the_system_llm(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(await settings_client.get(_PATH))
    assert body["defaultTenantLlmMode"] == "system_default"


async def test_default_tenant_llm_mode_can_be_changed_and_a_null_keeps_it(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(
        await settings_client.patch(_PATH, json={"defaultTenantLlmMode": "super_admin"})
    )
    assert body["defaultTenantLlmMode"] == "super_admin"

    body = assert_ok(
        await settings_client.patch(_PATH, json={"defaultTenantLlmMode": None})
    )
    assert body["defaultTenantLlmMode"] == "super_admin"


async def test_an_unknown_default_tenant_llm_mode_is_rejected(
    settings_client: AsyncClient,
) -> None:
    assert_err(
        await settings_client.patch(_PATH, json={"defaultTenantLlmMode": "everyone"}),
        code="VALIDATION_ERROR",
        status=422,
    )


async def test_knowledge_conversions_per_tenant_starts_at_two_and_a_null_keeps_it(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(await settings_client.get(_PATH))
    assert body["knowledgeConversionsPerTenant"] == 2

    body = assert_ok(
        await settings_client.patch(_PATH, json={"knowledgeConversionsPerTenant": 5})
    )
    assert body["knowledgeConversionsPerTenant"] == 5

    body = assert_ok(
        await settings_client.patch(_PATH, json={"knowledgeConversionsPerTenant": None})
    )
    assert body["knowledgeConversionsPerTenant"] == 5


async def test_knowledge_conversions_per_tenant_must_be_at_least_one(
    settings_client: AsyncClient,
) -> None:
    assert_err(
        await settings_client.patch(_PATH, json={"knowledgeConversionsPerTenant": 0}),
        code="VALIDATION_ERROR",
        status=422,
    )


async def test_get_never_returns_the_password(settings_client: AsyncClient) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    body = assert_ok(await settings_client.get(_PATH))
    assert "smtpPassword" not in body
    assert body["smtpPasswordSet"] is True


# ---------- update ----------


async def test_patch_applies_the_submitted_fields(settings_client: AsyncClient) -> None:
    body = assert_ok(await settings_client.patch(_PATH, json=_ENABLED_BODY))
    assert body["smtpEnabled"] is True
    assert body["smtpHost"] == "smtp.example.com"
    assert body["smtpPort"] == 2525
    assert body["smtpFromEmail"] == "a2flow@example.com"


async def test_patch_leaves_unset_fields_untouched(
    settings_client: AsyncClient,
) -> None:
    assert_ok(await settings_client.patch(_PATH, json=_ENABLED_BODY))
    body = assert_ok(await settings_client.patch(_PATH, json={"smtpPort": 465}))
    assert body["smtpPort"] == 465
    assert body["smtpHost"] == "smtp.example.com"


async def test_password_is_stored_encrypted(settings_client: AsyncClient) -> None:
    """The plaintext must never reach the column -- only Fernet ciphertext."""
    from dependencies.singletons import get_secret_cipher
    from infrastructure.database import get_session
    from main import app

    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert stored is not None
        assert stored.smtp_password is not None
        assert stored.smtp_password != "hunter2hunter2"
        assert get_secret_cipher().decrypt(stored.smtp_password) == "hunter2hunter2"
        break


async def test_empty_password_keeps_the_stored_one(
    settings_client: AsyncClient,
) -> None:
    """A blank field in the admin form must not wipe the saved password."""
    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    body = assert_ok(
        await settings_client.patch(_PATH, json={"smtpPassword": "", "smtpPort": 25})
    )
    assert body["smtpPasswordSet"] is True
    assert body["smtpPort"] == 25


async def test_omitted_password_keeps_the_stored_one(
    settings_client: AsyncClient,
) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    body = assert_ok(await settings_client.patch(_PATH, json={"smtpPort": 25}))
    assert body["smtpPasswordSet"] is True


async def test_explicit_null_password_clears_the_stored_password(
    settings_client: AsyncClient,
) -> None:
    """Unlike an empty string, an explicit ``null`` wipes the stored password."""
    from infrastructure.database import get_session
    from main import app

    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    body = assert_ok(
        await settings_client.patch(
            _PATH, json={"smtpEnabled": False, "smtpPassword": None}
        )
    )
    assert body["smtpPasswordSet"] is False

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert stored is not None
        assert stored.smtp_password is None
        break


async def test_clearing_all_smtp_settings_returns_to_seeded_defaults(
    settings_client: AsyncClient,
) -> None:
    """The bulk-clear PATCH the admin UI sends fully un-configures delivery."""
    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                **_ENABLED_BODY,
                "smtpUsername": "mailer",
                "smtpPassword": "hunter2hunter2",
            },
        )
    )
    cleared_body = {
        "smtpEnabled": False,
        "smtpHost": None,
        "smtpPort": 587,
        "smtpSecurity": "starttls",
        "smtpUsername": None,
        "smtpPassword": None,
        "smtpFromEmail": None,
        "smtpFromName": None,
    }
    body = assert_ok(await settings_client.patch(_PATH, json=cleared_body))
    assert body["smtpEnabled"] is False
    assert body["smtpHost"] is None
    assert body["smtpPort"] == 587
    assert body["smtpSecurity"] == "starttls"
    assert body["smtpUsername"] is None
    assert body["smtpFromEmail"] is None
    assert body["smtpFromName"] is None
    assert body["smtpPasswordSet"] is False


# ---------- validation ----------


async def test_enabling_without_a_host_is_rejected(
    settings_client: AsyncClient,
) -> None:
    err = assert_err(
        await settings_client.patch(
            _PATH, json={"smtpEnabled": True, "smtpFromEmail": "a@example.com"}
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "smtpHost" in err["details"]["reason"]


async def test_enabling_without_a_sender_address_is_rejected(
    settings_client: AsyncClient,
) -> None:
    err = assert_err(
        await settings_client.patch(
            _PATH, json={"smtpEnabled": True, "smtpHost": "smtp.example.com"}
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "smtpFromEmail" in err["details"]["reason"]


async def test_username_without_a_password_is_rejected(
    settings_client: AsyncClient,
) -> None:
    err = assert_err(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpUsername": "mailer"}
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "smtpPassword" in err["details"]["reason"]


async def test_disabled_settings_may_be_saved_incomplete(
    settings_client: AsyncClient,
) -> None:
    """Half-finished configuration is fine while delivery is switched off."""
    body = assert_ok(
        await settings_client.patch(_PATH, json={"smtpHost": "smtp.example.com"})
    )
    assert body["smtpEnabled"] is False
    assert body["smtpHost"] == "smtp.example.com"


async def test_out_of_range_port_is_rejected(settings_client: AsyncClient) -> None:
    assert_err(
        await settings_client.patch(_PATH, json={"smtpPort": 70000}),
        code="VALIDATION_ERROR",
        status=422,
    )


async def test_app_base_url_is_not_a_system_setting(
    settings_client: AsyncClient,
) -> None:
    """The base URL comes from ``APP_BASE_URL`` alone, never from this API."""
    body = assert_ok(
        await settings_client.patch(_PATH, json={"appBaseUrl": "http://localhost:3000"})
    )
    assert "appBaseUrl" not in body


# ---------- test send ----------


async def test_test_send_uses_the_stored_configuration(
    settings_client: AsyncClient, sender: _RecordingSender
) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH, json={**_ENABLED_BODY, "smtpPassword": "hunter2hunter2"}
        )
    )
    assert_ok(await settings_client.post(_TEST_PATH))
    assert len(sender.sent) == 1
    config = sender.sent[0]["config"]
    assert config.host == "smtp.example.com"
    assert config.port == 2525
    # Decrypted on the way out, not handed to the relay as ciphertext.
    assert config.password == "hunter2hunter2"


async def test_test_send_targets_the_callers_own_address(
    settings_client: AsyncClient, sender: _RecordingSender
) -> None:
    assert_ok(await settings_client.patch(_PATH, json=_ENABLED_BODY))
    assert_ok(
        await settings_client.post(
            _TEST_PATH, headers={"X-User-Email": "root@example.com"}
        )
    )
    assert sender.sent[0]["to"] == "root@example.com"


async def test_test_send_is_rejected_while_delivery_is_disabled(
    settings_client: AsyncClient, sender: _RecordingSender
) -> None:
    assert_err(
        await settings_client.post(_TEST_PATH),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert sender.sent == []


async def test_test_send_maps_a_relay_failure_to_502(
    settings_client: AsyncClient, sender: _RecordingSender
) -> None:
    from repositories.exceptions import EmailSendError

    assert_ok(await settings_client.patch(_PATH, json=_ENABLED_BODY))
    sender.error = EmailSendError("Connection refused by smtp.example.com")
    err = assert_err(
        await settings_client.post(_TEST_PATH),
        code="EMAIL_SEND_FAILED",
        status=502,
    )
    # The raw reason stays server-side: it can quote relay banners and the
    # configured AUTH username back at the caller.
    assert "Connection refused" not in str(err)


# ---------- privacy policy ----------


async def test_privacy_policy_url_reaches_the_sign_in_page_and_null_clears_it(
    settings_client: AsyncClient,
) -> None:
    url = "https://intranet.example/privacy"
    body = assert_ok(await settings_client.patch(_PATH, json={"privacyPolicyUrl": url}))
    assert body["privacyPolicyUrl"] == url
    options = "/api/v1/auth/login-options"
    resp = await settings_client.get(options, params={"host": "a2.test"})
    assert assert_ok(resp)["privacyPolicyUrl"] == url

    body = assert_ok(
        await settings_client.patch(_PATH, json={"privacyPolicyUrl": None})
    )
    assert body["privacyPolicyUrl"] is None
    resp = await settings_client.get(options, params={"host": "a2.test"})
    assert assert_ok(resp)["privacyPolicyUrl"] is None


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://example.com/p", ""])
async def test_a_non_http_privacy_policy_url_is_rejected(
    settings_client: AsyncClient, url: str
) -> None:
    assert_err(
        await settings_client.patch(_PATH, json={"privacyPolicyUrl": url}),
        code="VALIDATION_ERROR",
        status=422,
    )


# ---------- global vault ----------


async def test_global_vault_address_may_be_private(
    settings_client: AsyncClient,
) -> None:
    """Only a super admin sets it, and a Vault typically lives on a private address."""
    body = assert_ok(
        await settings_client.patch(_PATH, json={"vaultAddr": "https://10.0.0.5:8200"})
    )
    assert body["vaultAddr"] == "https://10.0.0.5:8200"
    # The credential is per tenant (on the tenant record), never global.
    assert not any(key.startswith("vault") and key != "vaultAddr" for key in body)


# ---------- LLM ----------


async def _stored_settings(client: AsyncClient) -> SystemSettings:
    from infrastructure.database import get_session
    from main import app

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert stored is not None
        result: SystemSettings = stored
        return result
    raise AssertionError("no session")


async def test_llm_defaults_to_nothing_stored(settings_client: AsyncClient) -> None:
    body = assert_ok(await settings_client.get(_PATH))
    assert body["llmModel"] is None
    assert body["llmApiKeySet"] is False
    assert "llmApiKey" not in body


async def test_llm_key_is_write_only_and_stored_encrypted(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher

    body = assert_ok(
        await settings_client.patch(
            _PATH,
            json={"llmModel": "litellm:openai/gpt-6.2-sol", "llmApiKey": "sk-secret"},
        )
    )

    assert body["llmModel"] == "litellm:openai/gpt-6.2-sol"
    assert body["llmApiKeySet"] is True
    assert "sk-secret" not in str(body)
    stored = await _stored_settings(settings_client)
    assert stored.llm_api_key is not None
    assert stored.llm_api_key != "sk-secret"
    assert get_secret_cipher().decrypt(stored.llm_api_key) == "sk-secret"


async def test_empty_or_omitted_llm_key_keeps_the_stored_one(
    settings_client: AsyncClient,
) -> None:
    assert_ok(await settings_client.patch(_PATH, json={"llmApiKey": "sk-secret"}))

    kept_empty = assert_ok(
        await settings_client.patch(_PATH, json={"llmApiKey": "", "llmModel": "m1"})
    )
    kept_omitted = assert_ok(await settings_client.patch(_PATH, json={"smtpPort": 25}))

    assert kept_empty["llmApiKeySet"] is True
    assert kept_omitted["llmApiKeySet"] is True
    assert kept_omitted["llmModel"] == "m1"


async def test_explicit_null_clears_the_llm_key_and_model(
    settings_client: AsyncClient,
) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH, json={"llmModel": "gemini-helium", "llmApiKey": "sk-secret"}
        )
    )

    body = assert_ok(
        await settings_client.patch(_PATH, json={"llmModel": None, "llmApiKey": None})
    )

    assert body["llmModel"] is None
    assert body["llmApiKeySet"] is False
    assert (await _stored_settings(settings_client)).llm_api_key is None


async def test_an_empty_llm_model_is_rejected(settings_client: AsyncClient) -> None:
    assert_err(
        await settings_client.patch(_PATH, json={"llmModel": ""}),
        "VALIDATION_ERROR",
        422,
    )


# ---------- CAPTCHA ----------


async def test_captcha_defaults_to_none_and_secret_is_write_only(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(await settings_client.get(_PATH))
    assert body["captchaProvider"] == "none"
    assert body["captchaSiteKey"] is None
    assert body["captchaSecretKeySet"] is False
    assert body["captchaProjectId"] is None
    assert body["captchaRecaptchaMode"] == "checkbox"
    assert body["captchaMinScore"] == 0.5
    assert "captchaSecretKey" not in body


async def test_captcha_turnstile_save_keep_and_clear_secret(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher

    body = assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "site-key-123",
                "captchaSecretKey": "secret-key-456",
            },
        )
    )
    assert body["captchaProvider"] == "turnstile"
    assert body["captchaSiteKey"] == "site-key-123"
    assert body["captchaSecretKeySet"] is True
    assert "captchaSecretKey" not in body
    assert "secret-key-456" not in str(body)

    stored = await _stored_settings(settings_client)
    assert stored.captcha_secret_key is not None
    assert stored.captcha_secret_key != "secret-key-456"
    assert get_secret_cipher().decrypt(stored.captcha_secret_key) == "secret-key-456"
    original_ciphertext = stored.captcha_secret_key

    kept_empty = assert_ok(
        await settings_client.patch(
            _PATH, json={"captchaSecretKey": "", "captchaSiteKey": "site-key-updated"}
        )
    )
    assert kept_empty["captchaSecretKeySet"] is True
    assert kept_empty["captchaSiteKey"] == "site-key-updated"
    assert (await _stored_settings(settings_client)).captcha_secret_key == (
        original_ciphertext
    )

    kept_omitted = assert_ok(await settings_client.patch(_PATH, json={"smtpPort": 25}))
    assert kept_omitted["captchaSecretKeySet"] is True
    assert (await _stored_settings(settings_client)).captcha_secret_key == (
        original_ciphertext
    )

    cleared = assert_ok(
        await settings_client.patch(
            _PATH,
            json={"captchaProvider": "none", "captchaSecretKey": None},
        )
    )
    assert cleared["captchaProvider"] == "none"
    assert cleared["captchaSecretKeySet"] is False
    assert (await _stored_settings(settings_client)).captcha_secret_key is None


async def test_captcha_validation_requires_fields_per_provider(
    settings_client: AsyncClient,
) -> None:
    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSecretKey": "secret-key-456",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaSiteKey" in err["details"]["reason"]

    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "site-key-123",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaSecretKey" in err["details"]["reason"]

    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "recaptcha_enterprise",
                "captchaSiteKey": "rc-site",
                "captchaSecretKey": "rc-secret",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaProjectId" in err["details"]["reason"]

    for bad_score in (-0.1, 1.1):
        assert_err(
            await settings_client.patch(_PATH, json={"captchaMinScore": bad_score}),
            code="VALIDATION_ERROR",
            status=422,
        )


async def test_switching_active_captcha_providers_requires_fresh_keys(
    settings_client: AsyncClient,
) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "turnstile-site",
                "captchaSecretKey": "turnstile-secret",
            },
        )
    )

    assert_err(
        await settings_client.patch(_PATH, json={"captchaProvider": "hcaptcha"}),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert_err(
        await settings_client.patch(
            _PATH,
            json={"captchaProvider": "hcaptcha", "captchaSiteKey": "new-site"},
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "hcaptcha",
                "captchaSiteKey": "new-site",
                "captchaSecretKey": "",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )

    switched = assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "hcaptcha",
                "captchaSiteKey": "new-site",
                "captchaSecretKey": "new-secret",
            },
        )
    )
    assert switched["captchaProvider"] == "hcaptcha"
    assert switched["captchaSiteKey"] == "new-site"
    assert switched["captchaSecretKeySet"] is True


async def test_disabling_captcha_drops_the_secret_so_the_next_provider_needs_its_own(
    settings_client: AsyncClient,
) -> None:
    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "turnstile-site",
                "captchaSecretKey": "turnstile-secret",
            },
        )
    )

    disabled = assert_ok(
        await settings_client.patch(_PATH, json={"captchaProvider": "none"})
    )
    assert disabled["captchaSecretKeySet"] is False

    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={"captchaProvider": "hcaptcha", "captchaSiteKey": "hcaptcha-site"},
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaSecretKey" in err["details"]["reason"]


async def test_captcha_secret_is_not_stored_while_captcha_is_disabled(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(
        await settings_client.patch(_PATH, json={"captchaSecretKey": "orphan-secret"})
    )
    assert body["captchaSecretKeySet"] is False


async def test_resolve_captcha_fails_closed_on_decryption_error(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher
    from infrastructure.database import get_session
    from main import app
    from repositories.exceptions import CaptchaUnavailableError
    from repositories.system_settings import SqlSystemSettingsRepository
    from services.system_settings import SystemSettingsService

    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "site-key-123",
                "captchaSecretKey": "secret-key-456",
            },
        )
    )

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert stored is not None
        stored.captcha_secret_key = "not-valid-fernet-ciphertext"
        session.add(stored)
        await session.commit()

        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        with pytest.raises(CaptchaUnavailableError):
            await service.resolve_captcha()
        break


async def test_captcha_min_score_zero_is_preserved_on_patch(
    settings_client: AsyncClient,
) -> None:
    body = assert_ok(await settings_client.patch(_PATH, json={"captchaMinScore": 0.0}))
    assert body["captchaMinScore"] == 0.0

    kept = assert_ok(await settings_client.patch(_PATH, json={"captchaMinScore": None}))
    assert kept["captchaMinScore"] == 0.0


async def test_resolve_captcha_returns_decrypted_config_and_none_when_disabled(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher
    from infrastructure.captcha import CaptchaConfig, CaptchaProvider, RecaptchaMode
    from infrastructure.database import get_session
    from main import app
    from repositories.system_settings import SqlSystemSettingsRepository
    from services.system_settings import SystemSettingsService

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.resolve_captcha() is None
        break

    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "recaptcha_enterprise",
                "captchaSiteKey": "rc-site",
                "captchaSecretKey": "rc-secret",
                "captchaProjectId": "gcp-project-1",
                "captchaRecaptchaMode": "score",
                "captchaMinScore": 0.7,
            },
        )
    )
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.resolve_captcha() == CaptchaConfig(
            provider=CaptchaProvider.recaptcha_enterprise,
            site_key="rc-site",
            secret_key="rc-secret",
            project_id="gcp-project-1",
            recaptcha_mode=RecaptchaMode.score,
            min_score=0.7,
        )
        break


@pytest.mark.parametrize(
    ("provider", "site_key", "secret_key", "project_id"),
    [
        ("turnstile", None, "encrypted-secret", None),
        ("turnstile", "ts-site", None, None),
        ("recaptcha_enterprise", "rc-site", "encrypted-secret", None),
    ],
)
async def test_resolve_captcha_fails_closed_when_required_fields_missing(
    settings_client: AsyncClient,
    provider: str,
    site_key: str | None,
    secret_key: str | None,
    project_id: str | None,
) -> None:
    from dependencies.singletons import get_secret_cipher
    from infrastructure.captcha import CaptchaProvider
    from infrastructure.database import get_session
    from main import app
    from repositories.exceptions import CaptchaUnavailableError
    from repositories.system_settings import SqlSystemSettingsRepository
    from services.system_settings import SystemSettingsService

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
        assert stored is not None
        stored.captcha_provider = CaptchaProvider(provider)
        stored.captcha_site_key = site_key
        stored.captcha_secret_key = (
            get_secret_cipher().encrypt(secret_key) if secret_key else None
        )
        stored.captcha_project_id = project_id
        session.add(stored)
        await session.commit()

        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        with pytest.raises(CaptchaUnavailableError):
            await service.resolve_captcha()
        break


async def test_public_captcha_returns_config_only_when_enabled_and_complete(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher
    from infrastructure.captcha import CaptchaPublicConfig, RecaptchaMode
    from infrastructure.database import get_session
    from main import app
    from repositories.system_settings import SqlSystemSettingsRepository
    from services.system_settings import SystemSettingsService

    session_factory = app.dependency_overrides[get_session]
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.public_captcha() is None
        break

    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "ts-site",
                "captchaSecretKey": "ts-secret",
            },
        )
    )
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.public_captcha() == CaptchaPublicConfig(
            provider="turnstile",
            site_key="ts-site",
            recaptcha_mode=None,
        )
        break

    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "hcaptcha",
                "captchaSiteKey": "hc-site",
                "captchaSecretKey": "hc-secret",
            },
        )
    )
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.public_captcha() == CaptchaPublicConfig(
            provider="hcaptcha",
            site_key="hc-site",
            recaptcha_mode=None,
        )
        break

    assert_ok(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "recaptcha_enterprise",
                "captchaSiteKey": "rc-site",
                "captchaSecretKey": "rc-secret",
                "captchaProjectId": "gcp-project",
                "captchaRecaptchaMode": "score",
                "captchaMinScore": 0.7,
            },
        )
    )
    async for session in session_factory():
        service = SystemSettingsService(
            SqlSystemSettingsRepository(session), get_secret_cipher()
        )
        assert await service.public_captcha() == CaptchaPublicConfig(
            provider="recaptcha_enterprise",
            site_key="rc-site",
            recaptcha_mode=RecaptchaMode.score,
        )
        break

    # Incomplete enabled rows return None.
    for provider, site_key, secret_key, project_id in (
        ("turnstile", None, "ts-secret", None),
        ("turnstile", "ts-site", None, None),
        ("recaptcha_enterprise", "rc-site", "rc-secret", None),
    ):
        async for session in session_factory():
            from infrastructure.captcha import CaptchaProvider

            stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
            assert stored is not None
            stored.captcha_provider = CaptchaProvider(provider)
            stored.captcha_site_key = site_key
            stored.captcha_secret_key = (
                get_secret_cipher().encrypt(secret_key) if secret_key else None
            )
            stored.captcha_project_id = project_id
            session.add(stored)
            await session.commit()

            service = SystemSettingsService(
                SqlSystemSettingsRepository(session), get_secret_cipher()
            )
            assert await service.public_captcha() is None
            break


async def test_captcha_whitespace_only_fields_are_rejected(
    settings_client: AsyncClient,
) -> None:
    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "   ",
                "captchaSecretKey": "valid-secret",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaSiteKey" in err["details"]["reason"]

    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "turnstile",
                "captchaSiteKey": "valid-site",
                "captchaSecretKey": "   ",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaSecretKey" in err["details"]["reason"]

    err = assert_err(
        await settings_client.patch(
            _PATH,
            json={
                "captchaProvider": "recaptcha_enterprise",
                "captchaSiteKey": "valid-site",
                "captchaSecretKey": "valid-secret",
                "captchaProjectId": "   ",
            },
        ),
        code="INVALID_SYSTEM_SETTINGS",
        status=422,
    )
    assert "captchaProjectId" in err["details"]["reason"]


async def test_resolve_and_public_captcha_fail_closed_on_blank_stored_values(
    settings_client: AsyncClient,
) -> None:
    from dependencies.singletons import get_secret_cipher
    from infrastructure.captcha import CaptchaProvider
    from infrastructure.database import get_session
    from main import app
    from repositories.exceptions import CaptchaUnavailableError
    from repositories.system_settings import SqlSystemSettingsRepository
    from services.system_settings import SystemSettingsService

    session_factory = app.dependency_overrides[get_session]
    for provider, site_key, secret_plain, project_id in (
        ("turnstile", "   ", "real-secret", None),
        ("turnstile", "real-site", "   ", None),
        ("recaptcha_enterprise", "real-site", "real-secret", "   "),
    ):
        async for session in session_factory():
            stored = await session.get(SystemSettings, SYSTEM_SETTINGS_ID)
            assert stored is not None
            stored.captcha_provider = CaptchaProvider(provider)
            stored.captcha_site_key = site_key
            stored.captcha_secret_key = get_secret_cipher().encrypt(secret_plain)
            stored.captcha_project_id = project_id
            session.add(stored)
            await session.commit()

            service = SystemSettingsService(
                SqlSystemSettingsRepository(session), get_secret_cipher()
            )
            if secret_plain.strip():
                assert await service.public_captcha() is None
            with pytest.raises(CaptchaUnavailableError):
                await service.resolve_captcha()
            break
