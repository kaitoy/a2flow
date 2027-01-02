# Pre-Configured Root TOTP Secret (`ROOT_TOTP_SECRET`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let operators pre-configure the seeded `root` user's TOTP two-factor secret via `ROOT_TOTP_SECRET` so `root` boots with MFA enabled and enrolled after every fresh start or daily demo reset.

**Architecture:** Add Base32 secret normalization and >= 128-bit validation in `backend/infrastructure/totp.py`, expose an optional fail-fast `root_totp_secret` setting on `backend/config.py` (with `hide_input_in_errors=True` so invalid values are never echoed), and encrypt and store the secret during initial `seed_root_user()` in `backend/infrastructure/bootstrap.py`. Wire the optional variable through Docker Compose, `.env.example`, and all six locales of the operator manual.

**Tech Stack:** Python 3.11+, FastAPI, SQLModel, Pydantic Settings v2, Cryptography (Fernet), pytest, Docusaurus manual (6 locales).

**Spec:** [docs/superpowers/specs/2027-01-02-root-totp-secret-design.md](../specs/2027-01-02-root-totp-secret-design.md)

## Global Constraints

- Zero new Python or npm runtime dependencies and no Alembic migrations.
- Seed-only for `root` (`seed_root_user()`): never affects `admin`, and never overwrites an existing `root` user on subsequent restarts.
- Fail-fast on invalid `ROOT_TOTP_SECRET` at startup (never fail open without MFA); blank or whitespace-only values are treated as unset (`None`).
- Never log `ROOT_TOTP_SECRET` or include its value in any validation error message.
- All documentation, comments, and commit messages in English (except `website/i18n/` translations); Google-style docstrings on all new/modified Python modules, classes, and public functions.
- Backend must pass `ruff check`, `ruff format --check`, `mypy`, and `pytest`; manual translations must pass `python website/scripts/check-translations.py`.

## Review Focus

1. **Formatted secret pasted from authenticator/password manager** (lowercase, spaces, hyphens, `=` padding, surrounding whitespace) -> normalized to canonical unpadded uppercase Base32 and produces matching TOTP codes (pinned in Task 1 & Task 2).
2. **Malformed Base32 (non-Base32 chars, embedded `=`, invalid length mod 8 in `{1, 3, 6}`, non-ASCII)** -> raises `ValueError` at startup rather than silently decoding garbage (pinned in Task 1).
3. **Secret leakage on invalid input** -> neither `totp.normalize_secret()` nor `Settings` (`ValidationError`) includes the submitted string in exception text (pinned in Task 1).
4. **Blank `ROOT_TOTP_SECRET=""` from Compose `${ROOT_TOTP_SECRET:-}`** -> treated as unset (`None`), leaving `root` with `totp_enabled=False` and `totp_secret=None` (pinned in Task 1 & Task 2).
5. **Seeded `root` sign-in flow** -> `AuthService.login` returns a verify-mode `TotpChallenge` (`secret is None`, `otpauth_uri is None`) and `complete_totp_login` accepts a code generated from the original `ROOT_TOTP_SECRET` (pinned in Task 2).

---

### Task 1: TOTP secret normalization and `ROOT_TOTP_SECRET` configuration

**Files:**
- Modify: `backend/infrastructure/totp.py`
- Modify: `backend/config.py`
- Test: `backend/tests/test_totp.py`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Consumes: none
- Produces:
  - `backend/infrastructure/totp.py`: `MIN_SECRET_BYTES: int = 16`, `normalize_secret(raw: str) -> str`
  - `backend/config.py`: `Settings.root_totp_secret: str | None` (default `None`, normalized canonical unpadded Base32 when set; `Settings.model_config` has `hide_input_in_errors=True`)

- [ ] **Step 1: Write failing tests for `totp.normalize_secret` and `Settings.root_totp_secret`**

In `backend/tests/test_totp.py`, add tests covering:

```python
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
```

In `backend/tests/test_config.py`, update `test_defaults_with_no_env_vars` to clear `"ROOT_TOTP_SECRET"` and assert `settings.root_totp_secret is None`, and add tests covering:

```python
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
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `cd backend; uv run pytest tests/test_totp.py tests/test_config.py -k "normalize_secret or root_totp_secret" -v`
Expected: FAIL (`AttributeError: module 'infrastructure.totp' has no attribute 'normalize_secret'` and `Settings` missing `root_totp_secret`).

- [ ] **Step 3: Implement `normalize_secret` in `backend/infrastructure/totp.py` and `root_totp_secret` in `backend/config.py`**

In `backend/infrastructure/totp.py`:
- Add `MIN_SECRET_BYTES = 16` (with docstring comment referencing RFC 4226 §4 128-bit minimum).
- Implement `normalize_secret(raw: str) -> str` with a Google-style docstring:
  - Ensure ASCII (`raw.isascii()`), strip all ASCII whitespace (`" \t\r\n"`) and hyphens (`"-"`), uppercase, strip trailing `"="`.
  - Reject empty string or remaining `"="` characters (embedded padding).
  - Pad with `"=" * (-len(cleaned) % 8)` and decode with `base64.b32decode(..., casefold=False)` catching `(ValueError, binascii.Error)`.
  - Reject `len(decoded) < MIN_SECRET_BYTES`.
  - Return `base64.b32encode(decoded).decode().rstrip("=")` (canonical unpadded uppercase Base32).
  - Raise `ValueError("TOTP secret must be a valid Base32 value encoding at least 16 bytes")` on any invalid input (never interpolating `raw`).

In `backend/config.py`:
- Set `hide_input_in_errors=True` in `Settings.model_config = SettingsConfigDict(...)`.
- Add `root_totp_secret: str | None = None` next to `root_password` and document it in `Settings`'s class docstring.
- Add `@field_validator("root_totp_secret", mode="before")` (`_normalize_root_totp_secret`):
  - If `value is None` or `(isinstance(value, str) and not value.strip())`, return `None`.
  - Otherwise if `isinstance(value, str)`, call `normalize_secret(value)` and re-raise any `ValueError` as `ValueError("ROOT_TOTP_SECRET must be a valid Base32 secret of at least 16 bytes (128 bits)") from None`.

- [ ] **Step 4: Run tests, ruff, and mypy to verify Task 1 passes**

Run: `cd backend; uv run pytest tests/test_totp.py tests/test_config.py -v; uv run ruff check infrastructure/totp.py config.py tests/test_totp.py tests/test_config.py; uv run mypy infrastructure/totp.py config.py tests/test_totp.py tests/test_config.py`
Expected: All tests PASS, 0 ruff errors, 0 mypy errors.

- [ ] **Step 5: Commit Task 1**

```bash
git add backend/infrastructure/totp.py backend/config.py backend/tests/test_totp.py backend/tests/test_config.py
git commit -m "feat(auth): add ROOT_TOTP_SECRET config and Base32 secret normalization"
```

---

### Task 2: Seed `root` with encrypted TOTP secret in `seed_root_user`

**Files:**
- Modify: `backend/infrastructure/bootstrap.py:318-355`
- Test: `backend/tests/test_bootstrap.py`

**Interfaces:**
- Consumes: `Settings.root_totp_secret: str | None` (from Task 1), `get_secret_cipher().encrypt(plaintext: str) -> str`, `totp.code_at`, `AuthService.login`, `AuthService.complete_totp_login`
- Produces: `seed_root_user(session: AsyncSession) -> None` seeds `root` with `totp_enabled=True` and Fernet-encrypted `totp_secret` when `ROOT_TOTP_SECRET` is set (leaving `totp_last_step=None`).

- [ ] **Step 1: Write failing tests in `backend/tests/test_bootstrap.py`**

Add tests in the `# ---------- seed_root_user ----------` section of `backend/tests/test_bootstrap.py`:

```python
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
    async with AsyncSession(engine) as session:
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
        result = await auth.complete_totp_login(challenge.cookie, code)
        assert result.user.username == "root"
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `cd backend; uv run pytest tests/test_bootstrap.py -k "totp" -v`
Expected: FAIL (`assert root.totp_enabled is True` fails because `seed_root_user` ignores `root_totp_secret`).

- [ ] **Step 3: Update `seed_root_user` in `backend/infrastructure/bootstrap.py`**

In `seed_root_user(session: AsyncSession) -> None`:
- Read `settings = get_settings()`.
- Resolve `password` from `settings.root_password` as before.
- Read `raw_totp_secret = settings.root_totp_secret`.
- Set `totp_enabled=raw_totp_secret is not None` and `totp_secret=get_secret_cipher().encrypt(raw_totp_secret) if raw_totp_secret is not None else None` on the created `User`.
- Update `seed_root_user`'s docstring to document `ROOT_TOTP_SECRET`.

- [ ] **Step 4: Run tests, ruff, and mypy to verify Task 2 passes**

Run: `cd backend; uv run pytest tests/test_bootstrap.py tests/test_totp.py -v; uv run ruff check infrastructure/bootstrap.py tests/test_bootstrap.py; uv run mypy infrastructure/bootstrap.py tests/test_bootstrap.py`
Expected: All tests PASS, 0 ruff errors, 0 mypy errors.

- [ ] **Step 5: Commit Task 2**

```bash
git add backend/infrastructure/bootstrap.py backend/tests/test_bootstrap.py
git commit -m "feat(bootstrap): seed root TOTP secret from ROOT_TOTP_SECRET"
```

---

### Task 3: Docker Compose, `.env.example`, and 6-language operator manual

**Files:**
- Modify: `compose.yml` (under `services.backend.environment` beside `ROOT_PASSWORD`)
- Modify: `compose.demo.yml` (header setup comment beside `ROOT_PASSWORD`)
- Modify: `.env.example` (under `# ---- Root user ----`)
- Modify: `backend/.env.example` (under `# ---- Root user ----`)
- Modify: `website/docs/operations/configuration.md` (`## Seeded users {#seeded-users}`)
- Modify: `website/i18n/ja/docusaurus-plugin-content-docs/current/operations/configuration.md`
- Modify: `website/i18n/es/docusaurus-plugin-content-docs/current/operations/configuration.md`
- Modify: `website/i18n/zh-CN/docusaurus-plugin-content-docs/current/operations/configuration.md`
- Modify: `website/i18n/ko/docusaurus-plugin-content-docs/current/operations/configuration.md`
- Modify: `website/i18n/fr/docusaurus-plugin-content-docs/current/operations/configuration.md`

**Interfaces:**
- Consumes: `ROOT_TOTP_SECRET` contract from Tasks 1–2 (optional Base32 secret >= 16 bytes, blank treated as unset, fail-fast on invalid value, seed-only for `root`, encrypted with master key).
- Produces: operator configuration templates and 6-language documentation.

- [ ] **Step 1: Update `compose.yml`, `compose.demo.yml`, `.env.example`, and `backend/.env.example`**

- In `compose.yml`, add `ROOT_TOTP_SECRET: ${ROOT_TOTP_SECRET:-}` right after `ROOT_PASSWORD: ${ROOT_PASSWORD:-}` with a concise comment explaining it pre-enrolls two-factor sign-in for `root` on initial creation.
- In `compose.demo.yml`, add `#      ROOT_TOTP_SECRET=<optional Base32 TOTP secret>` in the header's `.env` example block (it is inherited from `compose.yml`'s `services.backend.environment`).
- In `.env.example` and `backend/.env.example`, under `# ---- Root user ----`, document `# ROOT_TOTP_SECRET=` explaining:
  - Optional Base32 TOTP secret (at least 16 bytes / 128 bits) to pre-enable and enroll two-factor sign-in on the seeded `root` user on first startup.
  - Stored Fernet-encrypted; an invalid value stops startup; left unset/blank leaves MFA off.
  - Includes a one-liner (`python -c "import base64, secrets; print(base64.b32encode(secrets.token_bytes(20)).decode().rstrip('='))"`) or reusing the setup key shown during A2Flow TOTP enrollment.

- [ ] **Step 2: Update `website/docs/operations/configuration.md` and all 5 translations**

In `website/docs/operations/configuration.md` under `## Seeded users {#seeded-users}`:
- Add `| `ROOT_TOTP_SECRET` | — | Optional Base32 TOTP secret (at least 16 bytes / 128 bits) that pre-enables and enrolls two-factor sign-in for the seeded `root` user on first startup |` to the table right after `ROOT_PASSWORD`.
- Add a concise paragraph right after the password paragraph explaining:
  - Only read when `root` is first created (same seed-only rule as `ROOT_PASSWORD`), stored encrypted, never logged, and blank is treated as unset.
  - Spaces, hyphens, lowercase letters, and `=` padding are accepted; any invalid or too-short value stops startup rather than leaving `root` without two-factor sign-in.
  - You can generate a secret or copy the setup key shown when enrolling an authenticator app in A2Flow.

Translate the exact same table row and paragraph into `ja`, `es`, `zh-CN`, `ko`, and `fr` under `website/i18n/<locale>/docusaurus-plugin-content-docs/current/operations/configuration.md`, keeping identical Markdown structure and anchors.

- [ ] **Step 3: Verify translation parity and full backend verification**

Run:
1. `python website/scripts/check-translations.py` — Expected: exit 0 with no discrepancies.
2. `cd backend; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest tests/test_totp.py tests/test_config.py tests/test_bootstrap.py` — Expected: all checks and tests PASS.

- [ ] **Step 4: Commit Task 3**

```bash
git add compose.yml compose.demo.yml .env.example backend/.env.example website/docs/operations/configuration.md website/i18n/
git commit -m "docs: document ROOT_TOTP_SECRET in compose, env templates, and manual"
```
