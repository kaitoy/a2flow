"""Tests for the centralized ``Settings`` model and its process-wide cache."""

import pytest

from config import Settings, get_settings


def test_defaults_with_no_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "APP_BASE_URL",
        "CORS_ORIGINS",
        "DB_URL",
        "SYSTEM_DEFAULT_LLM_MODEL",
        "SYSTEM_DEFAULT_LLM_API_KEY",
        "DEFAULT_TENANT_LLM_MODE",
        "MAX_TENANTS",
        "ROLE_DESCRIPTION",
        "ROOT_TOTP_SECRET",
        "SESSION_COOKIE_SECURE",
        "SESSION_IDLE_TIMEOUT_SECONDS",
        "MCP_REGISTRY_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.cors_origins == ["http://localhost:3000"]
    assert settings.db_url == "sqlite:///a2flow.db"
    assert settings.system_default_llm_model is None
    assert settings.system_default_llm_api_key is None
    assert settings.default_tenant_llm_mode is None
    assert settings.max_tenants is None
    assert settings.root_totp_secret is None
    assert settings.session_cookie_secure is False
    assert settings.session_idle_timeout_seconds == 28800
    assert settings.mcp_registry_url == "https://registry.modelcontextprotocol.io"
    assert settings.reload is False


def test_cors_origins_splits_and_strips_comma_separated_string() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        cors_origins="http://a.example.com, http://b.example.com ,http://c.example.com",  # type: ignore[arg-type]
    )

    assert settings.cors_origins == [
        "http://a.example.com",
        "http://b.example.com",
        "http://c.example.com",
    ]


def test_oidc_allowed_private_hosts_splits_and_lowercases() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        oidc_allowed_private_hosts=" Keycloak.internal, idp.local ,",  # type: ignore[arg-type]
    )

    assert settings.oidc_allowed_private_hosts == ["keycloak.internal", "idp.local"]
    assert Settings(_env_file=None).oidc_allowed_private_hosts == []  # type: ignore[call-arg]


@pytest.mark.parametrize("raw", [None, "", "not-a-number"])
def test_session_idle_timeout_falls_back_on_missing_or_unparseable(
    raw: str | None,
) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        session_idle_timeout_seconds=raw,  # type: ignore[arg-type]
    )

    assert settings.session_idle_timeout_seconds == 28800


def test_session_idle_timeout_accepts_valid_numeric_string() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        session_idle_timeout_seconds="60",  # type: ignore[arg-type]
    )

    assert settings.session_idle_timeout_seconds == 60


def test_get_settings_is_cached_until_cleared() -> None:
    first = get_settings()
    second = get_settings()
    assert first is second

    get_settings.cache_clear()

    third = get_settings()
    assert third is not first


@pytest.mark.parametrize(
    "field",
    [
        "app_base_url",
        "smtp_enabled",
        "smtp_port",
        "smtp_host",
        "smtp_from_email",
        "default_tenant_llm_mode",
        "max_tenants",
    ],
)
def test_blank_system_settings_env_var_is_treated_as_unset(field: str) -> None:
    settings = Settings(_env_file=None, **{field: ""})  # type: ignore[call-arg,arg-type]

    assert getattr(settings, field) is None


def test_app_base_url_and_smtp_env_vars_default_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # config.Settings always reads real os.environ regardless of _env_file:
    # main.py's module-level load_dotenv() writes backend/.env's contents
    # straight into os.environ the first time anything in the same
    # pytest-xdist worker imports main, which then persists for the rest of
    # that worker's test run. Without clearing these explicitly, a developer
    # with real SMTP credentials configured in their local backend/.env would
    # see this test fail depending on test order.
    for var in (
        "APP_BASE_URL",
        "SMTP_ENABLED",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_SECURITY",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM_EMAIL",
        "SMTP_FROM_NAME",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.app_base_url is None
    assert settings.smtp_enabled is None
    assert settings.smtp_host is None
    assert settings.smtp_port is None
    assert settings.smtp_security is None
    assert settings.smtp_username is None
    assert settings.smtp_password is None
    assert settings.smtp_from_email is None
    assert settings.smtp_from_name is None


def _settings_with(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    """Build Settings from exactly ``env`` for the base-URL-related variables."""
    for var in (
        "APP_BASE_URL",
        "CORS_ORIGINS",
        "SESSION_COOKIE_SECURE",
    ):
        monkeypatch.delenv(var, raising=False)
    for var, value in env.items():
        monkeypatch.setenv(var, value)
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("https://a2flow.example.com", "https://a2flow.example.com"),
        ("https://a2flow.example.com/", "https://a2flow.example.com"),
        ("http://localhost:3000", "http://localhost:3000"),
    ],
)
def test_app_base_url_is_normalized_to_an_origin(
    monkeypatch: pytest.MonkeyPatch, raw: str, normalized: str
) -> None:
    assert _settings_with(monkeypatch, APP_BASE_URL=raw).app_base_url == normalized


@pytest.mark.parametrize(
    "raw",
    [
        "https://a2flow.example.com/app",
        "https://a2flow.example.com?x=1",
        "https://user:pw@a2flow.example.com",
        "https://a2flow.example.com:99999",
        "ftp://a2flow.example.com",
        "a2flow.example.com",
    ],
)
def test_app_base_url_that_is_not_an_origin_stops_startup(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    with pytest.raises(ValueError, match="APP_BASE_URL"):
        _settings_with(monkeypatch, APP_BASE_URL=raw)


def test_https_app_base_url_defaults_cors_and_secure_cookies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings_with(monkeypatch, APP_BASE_URL="https://a2flow.example.com")

    assert settings.cors_origins == ["https://a2flow.example.com"]
    assert settings.session_cookie_secure is True


def test_http_app_base_url_keeps_cookies_insecure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings_with(monkeypatch, APP_BASE_URL="http://localhost:3000")

    assert settings.cors_origins == ["http://localhost:3000"]
    assert settings.session_cookie_secure is False


def test_explicit_cors_and_cookie_settings_win_over_app_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings_with(
        monkeypatch,
        APP_BASE_URL="https://a2flow.example.com",
        CORS_ORIGINS="https://a.example.com,https://b.example.com",
        SESSION_COOKIE_SECURE="false",
    )

    assert settings.cors_origins == ["https://a.example.com", "https://b.example.com"]
    assert settings.session_cookie_secure is False


@pytest.mark.parametrize(
    ("base", "name", "expected"),
    [
        ("https://a2.example.com", "acme", "https://acme.a2.example.com"),
        ("http://localhost:3000", "acme-corp", "http://acme-corp.localhost:3000"),
        ("https://a2.example.com", "evil.example/", None),
        ("https://a2.example.com", "Acme", None),
        ("https://a2.example.com", "", None),
        ("http://192.168.1.10:3000", "acme", None),
        ("http://[::1]:3000", "acme", None),
    ],
)
def test_tenant_origin_prefixes_a_valid_tenant_name(
    monkeypatch: pytest.MonkeyPatch, base: str, name: str, expected: str | None
) -> None:
    settings = _settings_with(monkeypatch, APP_BASE_URL=base)

    assert settings.tenant_origin(name) == expected


def test_tenant_origin_needs_app_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_with(monkeypatch)

    assert settings.tenant_origin("acme") is None
    assert settings.tenant_from_host("acme.localhost") is None


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("acme.a2.example.com", "acme"),
        ("ACME.a2.example.com", "acme"),
        ("a2.example.com", None),
        ("x.acme.a2.example.com", None),
        ("acme.other.example.com", None),
        ("acmea2.example.com", None),
    ],
)
def test_tenant_from_host_reads_the_leading_label(
    monkeypatch: pytest.MonkeyPatch, host: str, expected: str | None
) -> None:
    settings = _settings_with(monkeypatch, APP_BASE_URL="https://a2.example.com")

    assert settings.tenant_from_host(host) == expected


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_root_totp_secret_is_treated_as_unset(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("ROOT_TOTP_SECRET", raw)
    assert Settings(_env_file=None).root_totp_secret is None  # type: ignore[call-arg]


def test_root_totp_secret_is_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "ROOT_TOTP_SECRET", "  gezd gnbv-gy3t qojq gezd gnbv gy3t qojq==== "
    )
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.root_totp_secret == "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    "raw",
    [
        "NOT_VALID_BASE32_SECRET_VALUE!!!",
        "GEZDGNBVGY3TQOJQ",  # 10 bytes, below 16-byte minimum
    ],
)
def test_invalid_root_totp_secret_stops_startup_without_leaking_value(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("ROOT_TOTP_SECRET", raw)
    with pytest.raises(ValueError, match="ROOT_TOTP_SECRET") as exc_info:
        Settings(_env_file=None)  # type: ignore[call-arg]
    assert raw not in str(exc_info.value)
