# Self-Service Sign-Up CAPTCHA Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add optional CAPTCHA verification (Cloudflare Turnstile, hCaptcha, and Google Cloud reCAPTCHA Enterprise in checkbox or score-based mode) to A2Flow's self-service sign-up flow, configurable via System Settings and `CAPTCHA_*` environment variable overrides.

**Architecture:** Flat CAPTCHA fields live on the singleton `system_settings` row with Fernet-encrypted `captcha_secret_key` and `CAPTCHA_*` startup overrides (`bootstrap.py`). A new `httpx`-based `CaptchaVerifier` in `backend/infrastructure/captcha.py` validates tokens fail-closed in `SignupService.request` before throttling or sending email, while `GET /auth/login-options` exposes only public widget configuration (`provider`, `siteKey`, `recaptchaMode`) to a zero-dependency `<CaptchaWidget>` on `/signup`.

**Tech Stack:** FastAPI, SQLModel, Alembic, `httpx`, Pydantic Settings, Next.js 16, React 19, TypeScript, react-hook-form, Zod, Vitest, MSW, Docusaurus (6 locales).

**Spec:** [docs/superpowers/specs/2026-12-27-signup-captcha-design.md](../specs/2026-12-27-signup-captcha-design.md)

## Global Constraints

- Zero new Python runtime dependencies (`backend/pyproject.toml`) and zero new npm runtime dependencies (`frontend/package.json`).
- CAPTCHA is opt-in (`captcha_provider = "none"` by default); existing sign-up deployments and tests with CAPTCHA off must continue working unchanged.
- `captcha_secret_key` is write-only, Fernet-encrypted in `system_settings`, never returned by any API endpoint, never logged (including via URL query strings — use `x-goog-api-key` header for Google Cloud), and included in `rotate_master_key`.
- Verification is strictly fail-closed: missing/invalid token returns HTTP 422 (`CAPTCHA_FAILED`); unreachable provider, non-2xx upstream response, or unreadable stored secret returns HTTP 502 (`CAPTCHA_UNAVAILABLE`).
- `BASE_CSP` in `frontend/src/lib/csp.ts` must remain unchanged on all routes except `/api-doc` and `/signup`; CAPTCHA `img-src` origins are added only via `SIGNUP_CSP` on `/signup`.
- Google-style Python docstrings on every added/modified module, class, and public function; JSDoc on every exported TypeScript symbol.
- All documentation, comments, and commit messages in English; all GUI strings in all 6 catalogs (`en`, `ja`, `es`, `zh-CN`, `ko`, `fr`); all manual updates in English plus all 5 translations (`ja`, `es`, `zh-CN`, `ko`, `fr`) passing `python website/scripts/check-translations.py`.
- Backend lint/typecheck (`ruff check`, `ruff format --check`, `mypy`) and frontend lint/build (`biome ci`, `pnpm build`) must pass.

## Review Focus

1. **Corrupted/undecryptable `captcha_secret_key` after Fernet key mismatch:** `SystemSettingsService.resolve_captcha()` must raise `CaptchaUnavailableError` (502) rather than returning `None` and silently bypassing CAPTCHA. (Pinned in Task 2.)
2. **Whitespace-only or omitted `captchaToken` when CAPTCHA is enabled:** `SignupService.request` must reject immediately with 422 `CAPTCHA_FAILED` without calling the upstream verifier or touching the per-email throttle. (Pinned in Task 3.)
3. **Direct switch from one active provider to a different active provider without fresh credentials:** Changing `turnstile` -> `hcaptcha` without supplying both a new `captchaSiteKey` and `captchaSecretKey` must fail both in backend `_assert_usable` (422) and in `SystemSettingsPage` client validation. (Pinned in Tasks 2 & 4.)
4. **Non-global client IP behind a reverse proxy or localhost (`127.0.0.1`, `172.18.0.2`, `::1`, malformed):** `CaptchaVerifier` must omit `remoteip`/`userIpAddress` instead of forwarding private/loopback proxy IPs. (Pinned in Task 1.)
5. **Spent token after a failed signup submit & score-mode `execute()` failure:** After any signup error (e.g. 429/502), visible widgets must reset and clear the token so submit is disabled until re-solved; in score mode, if `execute()` rejects, the error is surfaced and the submit button recovers from in-flight state without posting an empty token. (Pinned in Task 5.)

---

## File Structure

### Created
- `backend/infrastructure/captcha.py` — `CaptchaConfig`, `CaptchaPublicConfig`, `RECAPTCHA_SIGNUP_ACTION`, `CaptchaVerifier`, `get_captcha_verifier`
- `backend/alembic/versions/<rev>_add_system_settings_captcha.py` — Alembic migration adding 6 CAPTCHA columns to `system_settings` (down_revision `f4a8d2c61b37`)
- `backend/tests/test_captcha.py` — Unit tests for `CaptchaVerifier`
- `frontend/src/components/admin/captcha-settings-fields.tsx` — Form schema, mappers, validation, and fields for System Settings CAPTCHA section
- `frontend/src/components/auth/captcha-widget.tsx` — Zero-dependency script loader and widget for Turnstile, hCaptcha, and reCAPTCHA Enterprise (checkbox & score)
- `frontend/src/components/auth/captcha-widget.test.tsx` — Unit tests for `<CaptchaWidget>`

### Modified
- `backend/repositories/exceptions.py` — `CaptchaFailedError`, `CaptchaUnavailableError`
- `backend/dependencies/singletons.py` — `get_captcha_verifier`, `CaptchaVerifierDep`
- `backend/models/system_settings.py` — `CaptchaProvider`, `RecaptchaMode`, `DEFAULT_CAPTCHA_MIN_SCORE`, 6 columns on `SystemSettingsUpdate`/`SystemSettings`, read fields + `captcha_secret_key_set` on `SystemSettingsRead`
- `backend/services/system_settings.py` — Encrypt/keep/clear `captcha_secret_key`, non-nullable null-ignore, `_assert_usable` CAPTCHA rules, `public_captcha()`, `resolve_captcha()`
- `backend/config.py` — `captcha_*` env vars and `_blank_system_settings_env_is_unset`
- `backend/infrastructure/bootstrap.py` — `"CAPTCHA_*"` in `_SYSTEM_SETTINGS_ENV_GROUPS`, `captcha_secret_key` in `rotate_master_key()`
- `compose.demo.yml`, `.env.example`, `backend/.env.example` — Optional `CAPTCHA_*` env var pass-throughs / documentation
- `backend/services/signup.py` — `SignupRequest.captcha_token`, `SignupService` verifier injection and enforcement
- `backend/dependencies/service.py` — Wire `CaptchaVerifierDep` into `get_signup_service`
- `backend/routers/auth.py` — `LoginOptions.captcha`, pass `remote_ip` and `user_agent` in `POST /auth/signup`
- `backend/openapi.yaml` & `frontend/src/generated/api/*` — Regenerated OpenAPI spec and TypeScript/Zod SDK
- `frontend/src/lib/api.ts` — Re-export `CaptchaProvider`, `CaptchaPublicConfig`, `RecaptchaMode`; update `signup()` / `getLoginOptions()` typings
- `frontend/src/test/msw/handlers.ts` — Include default CAPTCHA fields on `SYSTEM_SETTINGS` fixture
- `frontend/src/app/(admin)/system-settings/page.tsx` & `page.test.tsx` — Integrate `CaptchaSettingsFields` and Clear CAPTCHA dialog
- `frontend/src/app/signup/page.tsx` & `page.test.tsx` — Integrate `<CaptchaWidget>` and token lifecycle
- `frontend/src/lib/csp.ts` & `frontend/next.config.ts` — Add `SIGNUP_CSP` scoped strictly to `/signup`
- `frontend/src/i18n/messages/{en,ja,es,zh-CN,ko,fr}.ts` — GUI copy and error messages
- `website/docs/{guides/system-settings,operations/configuration,getting-started/sign-up}.md` + `website/i18n/{ja,es,zh-CN,ko,fr}/...` — Manual pages
- `backend/tests/test_system_settings.py`, `backend/tests/test_bootstrap.py`, `backend/tests/test_signup.py`, `e2e/tests/account.e2e.ts` — Tests

---

### Task 1: Backend CAPTCHA Exceptions & Verifier

**Files:**
- Modify: `backend/repositories/exceptions.py`
- Create: `backend/infrastructure/captcha.py`
- Modify: `backend/dependencies/singletons.py`
- Test: `backend/tests/test_captcha.py`

**Interfaces:**
- Consumes: `httpx.AsyncClient`, `HttpMappedError` from `repositories.exceptions`
- Produces:
  - `repositories.exceptions.CaptchaFailedError` (`code = "CAPTCHA_FAILED"`, `http_status = 422`)
  - `repositories.exceptions.CaptchaUnavailableError(detail: str)` (`code = "CAPTCHA_UNAVAILABLE"`, `http_status = 502`, fixed public message, logs `detail` via `log()`)
  - `infrastructure.captcha.CaptchaProvider(StrEnum)` (`none`, `turnstile`, `hcaptcha`, `recaptcha_enterprise`)
  - `infrastructure.captcha.RecaptchaMode(StrEnum)` (`checkbox`, `score`)
  - `infrastructure.captcha.RECAPTCHA_SIGNUP_ACTION = "signup"`
  - `infrastructure.captcha.CaptchaPublicConfig(BaseModel)` (camelCase: `provider: Literal["turnstile", "hcaptcha", "recaptcha_enterprise"]`, `site_key: str`, `recaptcha_mode: RecaptchaMode | None = None`)
  - `infrastructure.captcha.CaptchaConfig(dataclass, frozen=True)` (`provider: CaptchaProvider`, `site_key: str`, `secret_key: str`, `project_id: str | None = None`, `recaptcha_mode: RecaptchaMode = RecaptchaMode.checkbox`, `min_score: float = 0.5`)
  - `infrastructure.captcha.CaptchaVerifier(transport: httpx.AsyncBaseTransport | None = None)` with `async def verify(self, config: CaptchaConfig, token: str, *, remote_ip: str | None = None, user_agent: str | None = None) -> None`
  - `infrastructure.captcha.get_captcha_verifier() -> CaptchaVerifier`
  - `dependencies.singletons.CaptchaVerifierDep`

- [ ] **Step 1: Write failing tests in `backend/tests/test_captcha.py`**

Create `backend/tests/test_captcha.py` using `httpx.MockTransport` covering:
- `test_turnstile_success_and_global_ip_forwarded`: asserts POST to `https://challenges.cloudflare.com/turnstile/v0/siteverify`, JSON body contains `secret`, `response`, and `remoteip="203.0.113.10"`.
- `test_turnstile_rejected_raises_captcha_failed`: `{"success": false, "error-codes": ["invalid-input-response"]}` raises `CaptchaFailedError`.
- `test_non_global_ips_are_omitted`: parametrized over `"127.0.0.1"`, `"172.18.0.2"`, `"::1"`, `"not-an-ip"`, `None` — asserts `"remoteip"` is absent from Turnstile & hCaptcha payloads and `"userIpAddress"` is absent from reCAPTCHA Enterprise payload.
- `test_hcaptcha_sends_form_encoded_with_sitekey_and_verifies`: asserts POST to `https://api.hcaptcha.com/siteverify` with `application/x-www-form-urlencoded`, form fields `secret`, `response`, `sitekey`, and global `remoteip`; verifies success and `{"success": false}` -> `CaptchaFailedError`.
- `test_recaptcha_enterprise_checkbox_passes_valid_action_and_uses_header_key`: asserts POST to `https://recaptchaenterprise.googleapis.com/v1/projects/my-proj/assessments` with NO `key=` query param, header `x-goog-api-key == secret`, JSON `event: {token, siteKey, expectedAction: "signup", userIpAddress, userAgent}`. Passes even if `riskAnalysis.score` is `0.3` when `tokenProperties.valid` is `True` and `tokenProperties.action == "signup"`.
- `test_recaptcha_enterprise_rejects_invalid_token_or_action_mismatch`: `valid=False` or `action="login"` raises `CaptchaFailedError`.
- `test_recaptcha_enterprise_score_mode_enforces_min_score`: `score=0.5` with `min_score=0.5` passes; `score=0.49` or missing `riskAnalysis.score` raises `CaptchaFailedError`.
- `test_upstream_http_error_timeout_and_bad_json_raise_unavailable_without_leaking_secret`: HTTP 500, `httpx.ConnectTimeout`, and invalid JSON each raise `CaptchaUnavailableError`, and `exc.public_message()` never contains the secret key.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend; uv run pytest tests/test_captcha.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'infrastructure.captcha'`).

- [ ] **Step 3: Implement exceptions, `infrastructure/captcha.py`, and singleton dependency**

1. Add `CaptchaFailedError` and `CaptchaUnavailableError` to `backend/repositories/exceptions.py` (modeled on `InvalidSignupLinkError` and `EmailSendError`).
2. Create `backend/infrastructure/captcha.py`:
   - Define `CaptchaProvider`, `RecaptchaMode`, `RECAPTCHA_SIGNUP_ACTION = "signup"`, `CaptchaPublicConfig`, `CaptchaConfig`, `_public_ip(remote_ip: str | None) -> str | None` (uses `ipaddress.ip_address` + `.is_global`), `CaptchaVerifier` (10s timeout, optional `transport` for tests, URL-encodes `project_id` with `urllib.parse.quote(..., safe="")`, uses `x-goog-api-key` header for Google Cloud, never logs tokens or secrets), and `@lru_cache(maxsize=1) def get_captcha_verifier() -> CaptchaVerifier`.
3. Re-export `get_captcha_verifier` and declare `CaptchaVerifierDep = Annotated[CaptchaVerifier, Depends(get_captcha_verifier)]` in `backend/dependencies/singletons.py`.

- [ ] **Step 4: Run tests, lint, and type check**

Run: `cd backend; uv run pytest tests/test_captcha.py -v; uv run ruff check infrastructure/captcha.py repositories/exceptions.py dependencies/singletons.py tests/test_captcha.py; uv run mypy infrastructure/captcha.py repositories/exceptions.py dependencies/singletons.py`
Expected: All tests PASS, zero Ruff/mypy errors.

- [ ] **Step 5: Commit**

```bash
git add backend/infrastructure/captcha.py backend/repositories/exceptions.py backend/dependencies/singletons.py backend/tests/test_captcha.py
git commit -m "feat(backend): add CAPTCHA verifier and domain exceptions"
```

---

### Task 2: System Settings Schema, Migration, Validation, Env Overrides & Master Key Rotation

**Files:**
- Modify: `backend/models/system_settings.py`
- Create: `backend/alembic/versions/<rev>_add_system_settings_captcha.py`
- Modify: `backend/services/system_settings.py`
- Modify: `backend/config.py`
- Modify: `backend/infrastructure/bootstrap.py`
- Modify: `compose.demo.yml`, `.env.example`, `backend/.env.example`
- Test: `backend/tests/test_system_settings.py`, `backend/tests/test_bootstrap.py`

**Interfaces:**
- Consumes: `CaptchaProvider`, `RecaptchaMode`, `CaptchaConfig`, `CaptchaPublicConfig` from `infrastructure.captcha` (re-exported from `models.system_settings`), `CaptchaUnavailableError` from `repositories.exceptions`
- Produces:
  - `models.system_settings.DEFAULT_CAPTCHA_MIN_SCORE = 0.5`
  - `SystemSettingsUpdate` / `SystemSettings` fields: `captcha_provider`, `captcha_site_key`, `captcha_secret_key`, `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score`
  - `SystemSettingsRead` fields: `captcha_provider`, `captcha_site_key`, `captcha_secret_key_set`, `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score`
  - `SystemSettingsService.public_captcha() -> CaptchaPublicConfig | None`
  - `SystemSettingsService.resolve_captcha() -> CaptchaConfig | None` (raises `CaptchaUnavailableError` if enabled and secret cannot be decrypted or required fields missing)
  - `Settings` fields: `captcha_provider`, `captcha_site_key`, `captcha_secret_key`, `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score`

- [ ] **Step 1: Write failing tests in `backend/tests/test_system_settings.py` and `backend/tests/test_bootstrap.py`**

Add tests in `backend/tests/test_system_settings.py`:
- `test_captcha_defaults_to_none_and_secret_is_write_only`: GET returns `captchaProvider="none"`, `captchaSecretKeySet=False`, `captchaRecaptchaMode="checkbox"`, `captchaMinScore=0.5`, and never contains `captchaSecretKey`.
- `test_captcha_turnstile_save_keep_and_clear_secret`: PATCH with `captchaProvider="turnstile"`, `captchaSiteKey`, `captchaSecretKey` encrypts secret in DB, returns `captchaSecretKeySet=True`; subsequent PATCH with `captchaSecretKey=""` or omitted preserves ciphertext; PATCH with `captchaProvider="none"` + `captchaSecretKey=None` clears secret.
- `test_captcha_validation_requires_fields_per_provider`: enabling `turnstile` without `captchaSiteKey` or `captchaSecretKey` returns 422; enabling `recaptcha_enterprise` without `captchaProjectId` returns 422; `captchaMinScore` outside `0.0..1.0` returns 422.
- `test_switching_active_captcha_providers_requires_fresh_keys`: with `turnstile` saved, PATCH `{captchaProvider: "hcaptcha"}` or `{captchaProvider: "hcaptcha", captchaSiteKey: "new"}` (omitting `captchaSecretKey`) returns 422; providing both new `captchaSiteKey` and `captchaSecretKey` succeeds (200).
- `test_resolve_captcha_fails_closed_on_decryption_error`: corrupt `captcha_secret_key` ciphertext in DB while `captcha_provider="turnstile"` -> `service.resolve_captcha()` raises `CaptchaUnavailableError` (not `None`).
- `test_public_captcha_returns_config_only_when_enabled_and_complete`: returns `None` when `none`; returns `CaptchaPublicConfig(provider="recaptcha_enterprise", site_key=..., recaptcha_mode=RecaptchaMode.score)` when configured (with `recaptcha_mode=None` for `turnstile`/`hcaptcha`).

Add tests in `backend/tests/test_bootstrap.py`:
- `test_apply_system_settings_env_overrides_applies_captcha_group`: setting `CAPTCHA_PROVIDER=turnstile`, `CAPTCHA_SITE_KEY`, `CAPTCHA_SECRET_KEY` populates and encrypts `system_settings`; blank `CAPTCHA_*` vars leave stored settings untouched; invalid `CAPTCHA_MIN_SCORE=2.0` logs warning without logging secret and leaves other groups unaffected.
- `test_rotate_master_key_reencrypts_captcha_secret_key`: stored `captcha_secret_key` encrypted under fallback key is re-encrypted under new master key and decrypts cleanly afterwards.

- [ ] **Step 2: Run new tests to verify they fail**

Run: `cd backend; uv run pytest tests/test_system_settings.py -k captcha -v; uv run pytest tests/test_bootstrap.py -k captcha -v`
Expected: FAIL (missing fields / methods).

- [ ] **Step 3: Implement model fields, Alembic migration, service logic, config, bootstrap, and deployment templates**

1. `backend/models/system_settings.py`: import and re-export `CaptchaProvider`, `RecaptchaMode` from `infrastructure.captcha`; add `DEFAULT_CAPTCHA_MIN_SCORE = 0.5`; add the 6 fields to `SystemSettingsUpdate`, non-nullable defaults + uncapped `captcha_secret_key` to `SystemSettings`, and read fields + `captcha_secret_key_set` to `SystemSettingsRead` (`from_settings` excludes `captcha_secret_key`).
2. Create Alembic migration in `backend/alembic/versions/` with `down_revision = "f4a8d2c61b37"` adding the 6 columns to `system_settings` with `server_default` on `captcha_provider` (`"none"`), `captcha_recaptcha_mode` (`"checkbox"`), and `captcha_min_score` (`sa.text("0.5")`).
3. `backend/services/system_settings.py`:
   - Encrypt/keep/clear `captcha_secret_key` in `update()` (matching `smtp_password`).
   - Add `captcha_provider`, `captcha_recaptcha_mode`, `captcha_min_score` to the ignore-null non-nullable fields loop.
   - Extend `_assert_usable(current, payload)` with CAPTCHA rules, including rejecting a direct change from one non-`none` `current.captcha_provider` to a different non-`none` provider unless both `captcha_site_key` and `captcha_secret_key` are non-empty in `payload`.
   - Implement `public_captcha() -> CaptchaPublicConfig | None` and `resolve_captcha() -> CaptchaConfig | None` (raising `CaptchaUnavailableError` if enabled and secret fails decryption or required fields are missing).
4. `backend/config.py`: add `captcha_provider`, `captcha_site_key`, `captcha_secret_key`, `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score` (all `str | None = None`, except `captcha_min_score: float | None = None`), and include all 6 in `_blank_system_settings_env_is_unset`.
5. `backend/infrastructure/bootstrap.py`: add `"CAPTCHA_*"` group to `_SYSTEM_SETTINGS_ENV_GROUPS` and `rotate(settings, "captcha_secret_key", "The CAPTCHA secret key")` in `rotate_master_key()`.
6. Add optional `${CAPTCHA_*:-}` pass-throughs to `compose.demo.yml` (under `services.backend.environment`) and commented `CAPTCHA_*` examples to `.env.example` and `backend/.env.example`.

- [ ] **Step 4: Run tests, migration check, lint, and type check**

Run: `cd backend; uv run pytest tests/test_system_settings.py tests/test_bootstrap.py -v; uv run ruff check models/system_settings.py services/system_settings.py config.py infrastructure/bootstrap.py; uv run mypy models/system_settings.py services/system_settings.py config.py infrastructure/bootstrap.py`
Expected: All tests PASS, zero Ruff/mypy errors.

- [ ] **Step 5: Commit**

```bash
git add backend/models/system_settings.py backend/alembic/versions/ backend/services/system_settings.py backend/config.py backend/infrastructure/bootstrap.py compose.demo.yml .env.example backend/.env.example backend/tests/test_system_settings.py backend/tests/test_bootstrap.py
git commit -m "feat(backend): add CAPTCHA fields and env overrides to SystemSettings"
```

---

### Task 3: Sign-Up Service, Auth Router, and OpenAPI / Frontend API Binding Sync

**Files:**
- Modify: `backend/services/signup.py`
- Modify: `backend/dependencies/service.py`
- Modify: `backend/routers/auth.py`
- Modify: `backend/tests/test_signup.py`
- Modify: `backend/openapi.yaml` (generated)
- Modify: `frontend/src/generated/api/*` (generated)
- Modify: `frontend/src/lib/api.ts`
- Modify: `frontend/src/test/msw/handlers.ts`

**Interfaces:**
- Consumes: `CaptchaVerifier`, `CaptchaVerifierDep`, `SystemSettingsService.public_captcha()`, `SystemSettingsService.resolve_captcha()`, `CaptchaFailedError`, `CaptchaUnavailableError`
- Produces:
  - `POST /api/v1/auth/signup` accepting optional `captchaToken` (`SignupRequest.captcha_token`)
  - `GET /api/v1/auth/login-options` returning `captcha: CaptchaPublicConfig | null`
  - Frontend types in `@/lib/api`: `CaptchaProvider`, `CaptchaPublicConfig`, `RecaptchaMode`, updated `LoginOptions`, `SignupRequest`, `SystemSettings`, `SystemSettingsUpdate`

- [ ] **Step 1: Write failing tests in `backend/tests/test_signup.py`**

Update `FakeMail` to also implement `public_captcha()` and `resolve_captcha()` (defaulting to `None`), add a `FakeCaptchaVerifier` fixture, and add tests:
- `test_login_options_exposes_public_captcha_only_when_signup_offered`: returns `captcha: {provider, siteKey, recaptchaMode}` on main host when signup & CAPTCHA enabled; returns `captcha: null` when CAPTCHA disabled or on a tenant subdomain; never includes `secretKey`.
- `test_signup_rejects_missing_or_blank_captcha_token_before_throttle`: with CAPTCHA enabled, omitted `captchaToken` and `captchaToken="   "` return 422 `CAPTCHA_FAILED`, make 0 calls to verifier, send 0 emails, and do not trip the 1-minute throttle when a valid request follows immediately.
- `test_signup_rejects_failed_or_unavailable_captcha`: verifier raising `CaptchaFailedError` returns 422 `CAPTCHA_FAILED`; verifier raising `CaptchaUnavailableError` returns 502 `CAPTCHA_UNAVAILABLE`; neither sends email.
- `test_signup_passes_valid_captcha_token_and_metadata_to_verifier`: valid token succeeds (200), passes `token`, `remote_ip`, and `user_agent` to verifier, and mails the confirmation link.

- [ ] **Step 2: Run signup tests to verify they fail**

Run: `cd backend; uv run pytest tests/test_signup.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement backend signup & router changes and regenerate OpenAPI / frontend bindings**

1. `backend/services/signup.py`:
   - Add `captcha_token: str | None = Field(default=None, max_length=16384)` to `SignupRequest`.
   - Accept `captcha_verifier: CaptchaVerifier` in `SignupService.__init__`.
   - Update `SignupService.request(self, data: SignupRequest, *, remote_ip: str | None = None, user_agent: str | None = None) -> None`: after SMTP/capacity checks and **before** the 1-minute `PendingSignup` throttle query, resolve `captcha = await self._system_settings.resolve_captcha()`; if not `None`, reject blank/missing `data.captcha_token` with `CaptchaFailedError()` and call `await self._captcha.verify(captcha, data.captcha_token, remote_ip=remote_ip, user_agent=user_agent)`.
2. `backend/dependencies/service.py`: inject `captcha_verifier: CaptchaVerifierDep` into `get_signup_service`.
3. `backend/routers/auth.py`:
   - Add `captcha: CaptchaPublicConfig | None = None` to `LoginOptions`.
   - In `login_options(...)`, populate `captcha = await system_settings.public_captcha() if signup else None`.
   - In `signup(...)`, add `request: Request` parameter and pass `remote_ip=request.client.host if request.client else None`, `user_agent=request.headers.get("user-agent")` to `service.request(...)`.
4. Regenerate OpenAPI & frontend bindings:
   - Run: `cd frontend; pnpm generate:api`
   - Update `frontend/src/lib/api.ts` to re-export `CaptchaProvider`, `CaptchaPublicConfig`, and `RecaptchaMode`, and verify `signup` / `getLoginOptions` / `getSystemSettings` / `updateSystemSettings` match generated SDK types.
   - Update `SYSTEM_SETTINGS` in `frontend/src/test/msw/handlers.ts` with default CAPTCHA fields (`captchaProvider: "none"`, `captchaSiteKey: null`, `captchaSecretKeySet: false`, `captchaProjectId: null`, `captchaRecaptchaMode: "checkbox"`, `captchaMinScore: 0.5`).

- [ ] **Step 4: Run backend tests, lint, mypy, and frontend typecheck**

Run: `cd backend; uv run pytest tests/test_signup.py -v; uv run ruff check services/signup.py routers/auth.py dependencies/service.py tests/test_signup.py; uv run mypy services/signup.py routers/auth.py dependencies/service.py`
Run: `cd frontend; pnpm test -- --run src/app/signup/page.test.tsx src/app/(admin)/system-settings/page.test.tsx`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/services/signup.py backend/dependencies/service.py backend/routers/auth.py backend/tests/test_signup.py backend/openapi.yaml frontend/src/generated/api/ frontend/src/lib/api.ts frontend/src/test/msw/handlers.ts
git commit -m "feat: wire CAPTCHA into signup API and regenerate frontend bindings"
```

---

### Task 4: Frontend i18n Catalogs & System Settings CAPTCHA UI

**Files:**
- Modify: `frontend/src/i18n/messages/en.ts`
- Modify: `frontend/src/i18n/messages/ja.ts`
- Modify: `frontend/src/i18n/messages/es.ts`
- Modify: `frontend/src/i18n/messages/zh-CN.ts`
- Modify: `frontend/src/i18n/messages/ko.ts`
- Modify: `frontend/src/i18n/messages/fr.ts`
- Create: `frontend/src/components/admin/captcha-settings-fields.tsx`
- Modify: `frontend/src/app/(admin)/system-settings/page.tsx`
- Test: `frontend/src/app/(admin)/system-settings/page.test.tsx`

**Interfaces:**
- Consumes: `CaptchaProvider`, `RecaptchaMode`, `SystemSettings`, `SystemSettingsUpdate` from `@/lib/api`; `zSystemSettingsUpdate` from `@/generated/api/zod.gen`
- Produces:
  - `CaptchaSettingsFields`, `captchaShape`, `toCaptchaFormValues`, `toCaptchaBody`, `refineCaptcha`, `EMPTY_CAPTCHA_VALUES`, `CLEARED_CAPTCHA_BODY` in `frontend/src/components/admin/captcha-settings-fields.tsx`
  - i18n keys across all 6 catalogs: `systemSettings.captcha.*`, `signup.captcha.*`, `errors.CAPTCHA_FAILED`, `errors.CAPTCHA_UNAVAILABLE`

- [ ] **Step 1: Write failing tests in `frontend/src/app/(admin)/system-settings/page.test.tsx`**

Add tests covering:
- Renders CAPTCHA section defaulted to None, hiding site/secret/project fields until a provider is picked.
- Selecting Cloudflare Turnstile shows Site Key and Secret Key; submitting without them shows validation errors; submitting with both sends `captchaProvider: "turnstile"`, `captchaSiteKey`, `captchaSecretKey`.
- Selecting Google Cloud reCAPTCHA Enterprise shows Site Key, API Key, Google Cloud Project ID, Key Type (`Checkbox` / `Score-based`); choosing `Score-based` shows Minimum Score (validates `0`–`1`, rejects `1.5`); saving sends all reCAPTCHA Enterprise fields.
- With Turnstile already saved (`captchaSecretKeySet: true`), leaving Secret Key blank on save omits `captchaSecretKey` from PATCH body; switching directly to hCaptcha without entering a new Secret Key fails client-side validation.
- Clicking **Clear CAPTCHA settings** and confirming sends `CLEARED_CAPTCHA_BODY` (`captchaProvider: "none"`, `captchaSiteKey: null`, `captchaSecretKey: null`, `captchaProjectId: null`, `captchaRecaptchaMode: "checkbox"`, `captchaMinScore: 0.5`) and resets fields.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd frontend; pnpm test -- --run src/app/(admin)/system-settings/page.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Add i18n keys to all 6 catalogs and implement `CaptchaSettingsFields` + `SystemSettingsPage` integration**

1. Add consistent keys across `en.ts`, `ja.ts`, `es.ts`, `zh-CN.ts`, `ko.ts`, `fr.ts` (including `errors.CAPTCHA_FAILED`, `errors.CAPTCHA_UNAVAILABLE`, `systemSettings.captcha.*`, `signup.captcha.*`). Run `i18n.test.tsx` to guarantee key parity across all 6 locales.
2. Create `frontend/src/components/admin/captcha-settings-fields.tsx` (following `llm-settings-fields.tsx` / `sso-settings-fields.tsx` structure and `DESIGN.md` styles):
   - Provider picker (`None`, `Cloudflare Turnstile`, `hCaptcha`, `Google Cloud reCAPTCHA Enterprise`) using existing shared UI controls.
   - Conditional fields for non-`none` providers; adaptive label (`API Key` for `recaptcha_enterprise`, `Secret Key` for Turnstile/hCaptcha); write-only placeholder when `secretSaved && provider === savedProvider`; Google Cloud Project ID + Checkbox/Score-based `SegmentedControl` + Minimum Score input (shown when `score` mode).
   - `refineCaptcha(values, { secretSaved, savedProvider }, ctx)` enforcing required fields and requiring a fresh secret key when switching directly between two different active providers (`savedProvider !== "none" && values.captchaProvider !== "none" && values.captchaProvider !== savedProvider`).
   - Export `EMPTY_CAPTCHA_VALUES` and `CLEARED_CAPTCHA_BODY`.
3. Wire `CaptchaSettingsFields` into `frontend/src/app/(admin)/system-settings/page.tsx` with `captchaSecretSet` + `savedCaptchaProvider` state and a **Clear CAPTCHA settings** button + `ConfirmDialog`.

- [ ] **Step 4: Run frontend tests and Biome check**

Run: `cd frontend; pnpm test -- --run src/i18n/i18n.test.tsx src/app/(admin)/system-settings/page.test.tsx; pnpm ci`
Expected: All PASS, zero Biome errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/i18n/messages/ frontend/src/components/admin/captcha-settings-fields.tsx frontend/src/app/(admin)/system-settings/page.tsx frontend/src/app/(admin)/system-settings/page.test.tsx
git commit -m "feat(frontend): add CAPTCHA configuration UI to System Settings and i18n catalogs"
```

---

### Task 5: Frontend `<CaptchaWidget>`, Sign-Up Integration & `/signup` CSP

**Files:**
- Create: `frontend/src/components/auth/captcha-widget.tsx`
- Create: `frontend/src/components/auth/captcha-widget.test.tsx`
- Modify: `frontend/src/app/signup/page.tsx`
- Modify: `frontend/src/app/signup/page.test.tsx`
- Modify: `frontend/src/lib/csp.ts`
- Modify: `frontend/next.config.ts`

**Interfaces:**
- Consumes: `CaptchaPublicConfig`, `getLoginOptions`, `signup` from `@/lib/api`
- Produces:
  - `CaptchaWidget` & `CaptchaWidgetHandle` (`execute(): Promise<string>`) in `frontend/src/components/auth/captcha-widget.tsx`
  - `SIGNUP_CSP` in `frontend/src/lib/csp.ts`

- [ ] **Step 1: Write failing tests in `captcha-widget.test.tsx` and `signup/page.test.tsx`**

Create `frontend/src/components/auth/captcha-widget.test.tsx`:
- Renders Turnstile widget via mocked `window.turnstile.render`, invokes `onTokenChange(token)` on callback, clears token on `expired-callback`/`error-callback`, calls `turnstile.reset` when `resetKey` increments, and calls `turnstile.remove` on unmount.
- Renders hCaptcha widget via mocked `window.hcaptcha.render`, propagates token / expiration / reset / remove.
- Renders reCAPTCHA Enterprise checkbox via mocked `window.grecaptcha.enterprise.ready` + `render` with `action: "signup"`, propagates token / expiration / `reset`.
- In reCAPTCHA Enterprise score mode, renders no checkbox widget; calling imperative `ref.current.execute()` calls `grecaptcha.enterprise.execute(siteKey, { action: "signup" })` and returns the token.
- Shows inline load-error message (`signup.captcha.loadError`) if script loading fails.

Update `frontend/src/app/signup/page.test.tsx`:
- With `captcha: { provider: "turnstile", siteKey: "pk-test", recaptchaMode: null }`: submit button is disabled until widget emits a token; submitting sends `{ ...form, captchaToken: "tok-123" }`; when `POST /auth/signup` fails (e.g. 429 or 422), widget resets and submit button returns to disabled until solved again.
- With `captcha: { provider: "recaptcha_enterprise", siteKey: "rc-key", recaptchaMode: "score" }`: submit button is enabled; clicking submit calls `execute()`, sends `{ ...form, captchaToken: "score-tok" }`; if `execute()` rejects, `POST /auth/signup` is NOT called, an error toast is shown, and submit button recovers from disabled/in-flight state.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd frontend; pnpm test -- --run src/components/auth/captcha-widget.test.tsx src/app/signup/page.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement `<CaptchaWidget>`, update `SignupPage`, and add `SIGNUP_CSP`**

1. Create `frontend/src/components/auth/captcha-widget.tsx`:
   - Deduplicated script loader map (`Map<string, Promise<void>>`) that injects `<script async defer>` once per URL and removes failed entries so retries work.
   - Theme helper reading current document theme (`dark` vs `light`).
   - Support all 4 modes: `turnstile`, `hcaptcha`, `recaptcha_enterprise` (`checkbox`), `recaptcha_enterprise` (`score` via `useImperativeHandle` exposing `execute()`).
   - Clean teardown on unmount and widget reset when `resetKey` changes.
2. Update `frontend/src/app/signup/page.tsx`:
   - Store `captcha: CaptchaPublicConfig | null` from `getLoginOptions`.
   - Maintain `captchaToken`, `resetKey`, and `captchaRef` (`CaptchaWidgetHandle`).
   - For visible widgets (`captcha !== null && !(captcha.provider === "recaptcha_enterprise" && captcha.recaptchaMode === "score")`), disable submit while `!captchaToken`, and pass `captchaToken` in the `signup(...)` payload only when `captcha !== null` (preserving the exact request body when CAPTCHA is disabled).
   - For score mode, call `await captchaRef.current.execute()` inside `submit.run(...)` before `signup({ ...form, captchaToken })`; if `execute()` throws, dispatch error toast (`t("signup.captcha.loadError")`) and abort without calling `signup()`.
   - In `catch` of signup request failure, clear `captchaToken` and increment `resetKey`.
3. Update `frontend/src/lib/csp.ts` and `frontend/next.config.ts`:
   - Export `SIGNUP_CSP` in `frontend/src/lib/csp.ts` adding `https://challenges.cloudflare.com https://hcaptcha.com https://*.hcaptcha.com https://www.google.com https://www.gstatic.com` to `img-src` while preserving `media-src 'self' data: blob:` and keeping `BASE_CSP` untouched.
   - Update `frontend/next.config.ts` catch-all header regex to `/:path((?!api-doc$|signup$).*)` and add `{ source: '/signup', headers: [{ key: 'Content-Security-Policy', value: SIGNUP_CSP }] }`.

- [ ] **Step 4: Run full frontend test suite, Biome, and Next.js build**

Run: `cd frontend; pnpm test -- --run; pnpm ci; pnpm build`
Expected: All unit tests PASS, zero Biome issues, clean production build (verifying `sdk.` calls and types).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/auth/captcha-widget.tsx frontend/src/components/auth/captcha-widget.test.tsx frontend/src/app/signup/page.tsx frontend/src/app/signup/page.test.tsx frontend/src/lib/csp.ts frontend/next.config.ts
git commit -m "feat(frontend): add CaptchaWidget to signup page and scope signup CSP"
```

---

### Task 6: Manual Documentation (6 Locales) & E2E Tests

**Files:**
- Modify: `website/docs/guides/system-settings.md`
- Modify: `website/docs/operations/configuration.md`
- Modify: `website/docs/getting-started/sign-up.md`
- Modify: `website/i18n/{ja,es,zh-CN,ko,fr}/docusaurus-plugin-content-docs/current/guides/system-settings.md`
- Modify: `website/i18n/{ja,es,zh-CN,ko,fr}/docusaurus-plugin-content-docs/current/operations/configuration.md`
- Modify: `website/i18n/{ja,es,zh-CN,ko,fr}/docusaurus-plugin-content-docs/current/getting-started/sign-up.md`
- Modify: `e2e/tests/account.e2e.ts`

**Interfaces:**
- Consumes: UI labels from `frontend/src/i18n/messages/{en,ja,es,zh-CN,ko,fr}.ts`, `CAPTCHA_*` env var names from `backend/config.py`
- Produces: Complete 6-locale operator/user manual updates and e2e verification

- [ ] **Step 1: Update English manual pages**

Follow `CLAUDE.md` manual rules (no REST endpoints, no DB/library names, describe what users/operators see on screen, environment variables only in `operations/configuration.md`):
- `website/docs/guides/system-settings.md`: add `## Sign-up CAPTCHA {#captcha}` documenting provider options (**None**, **Cloudflare Turnstile**, **hCaptcha**, **Google Cloud reCAPTCHA Enterprise**), **Site Key**, **Secret Key** / **API Key** (write-only), **Google Cloud Project ID**, **Key Type** (**Checkbox** / **Score-based**), **Minimum Score**, and **Clear CAPTCHA settings**.
- `website/docs/operations/configuration.md`: under `## Sign-up {#sign-up}` (or a `### CAPTCHA {#captcha}` subsection), document `CAPTCHA_PROVIDER`, `CAPTCHA_SITE_KEY`, `CAPTCHA_SECRET_KEY`, `CAPTCHA_PROJECT_ID`, `CAPTCHA_RECAPTCHA_MODE`, `CAPTCHA_MIN_SCORE`, their startup-override behavior, and a note that behind a reverse proxy setting `FORWARDED_ALLOW_IPS` lets A2Flow pass the visitor's public IP for risk scoring.
- `website/docs/getting-started/sign-up.md`: note in step 2 of **Creating your account** that a deployment may require completing a CAPTCHA before choosing **Create account**, linking to `../guides/system-settings.md#captcha`.

- [ ] **Step 2: Translate all 3 pages across `ja`, `es`, `zh-CN`, `ko`, and `fr`**

Match every `{#anchor}` id to the English slug and match every bold UI label exactly to `frontend/src/i18n/messages/<locale>.ts`.

- [ ] **Step 3: Validate manual translations and build the manual site**

Run: `python website/scripts/check-translations.py`
Run: `cd website; pnpm build`
Expected: Translation checker exits 0 with no discrepancies; Docusaurus builds all 6 locales with zero broken links.

- [ ] **Step 4: Update `e2e/tests/account.e2e.ts`**

Add a test under the sign-up / system-settings section verifying:
- Super Admin opens **System Settings**, configures Cloudflare Turnstile with test keys, saves, verifies the saved state persists on reload (`captchaSecretKeySet` placeholder shown).
- Calling `POST /api/v1/auth/signup` without a `captchaToken` returns HTTP 422 (`CAPTCHA_FAILED`) while CAPTCHA is enabled.
- Super Admin clicks **Clear CAPTCHA settings** and confirms, restoring `captchaProvider: "none"` in a `finally` block so subsequent signup tests stay unaffected.

- [ ] **Step 5: Run full backend suite and commit**

Run: `cd backend; uv run pytest; uv run ruff check .; uv run ruff format --check .; uv run mypy .`
Run: `cd frontend; pnpm test -- --run; pnpm ci`
```bash
git add website/docs/ website/i18n/ e2e/tests/account.e2e.ts
git commit -m "docs,test: document signup CAPTCHA in all locales and add e2e coverage"
```
