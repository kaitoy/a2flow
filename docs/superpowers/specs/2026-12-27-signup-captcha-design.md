# Self-Service Sign-Up CAPTCHA Design

Date: 2026-12-27
Status: Approved

## Intent & Why

Self-service sign-up (`POST /api/v1/auth/signup`) is an unauthenticated endpoint that sends an outbound confirmation email via the configured SMTP relay and reserves a pending sign-up row. Today its only abuse controls are a 1-minute per-email-address throttle (`RESEND_INTERVAL`) and the deployment-wide `max_tenants` cap. Automated bots can still spray requests across distinct email addresses to abuse the SMTP relay, exhaust tenant capacity, or pollute `pending_signups`.

Adding optional CAPTCHA verification to the self-service sign-up form lets operators require proof of human interaction before any confirmation email is sent, while supporting the three major hosted CAPTCHA providers operators commonly already run on: **Cloudflare Turnstile**, **hCaptcha**, and **Google Cloud reCAPTCHA Enterprise**.

## Goals, Non-Goals, and Anti-Goals

### Goals
- Support three CAPTCHA providers on the self-service sign-up flow:
  1. **Cloudflare Turnstile** (`siteverify` API)
  2. **hCaptcha** (`siteverify` API)
  3. **Google Cloud reCAPTCHA Enterprise** (`CreateAssessment` REST API, supporting both **Checkbox** and **Score-based** keys)
- Keep CAPTCHA **opt-in** (`none` by default), so existing deployments with self-service sign-up keep working unchanged until an operator enables a provider.
- Manage CAPTCHA settings in **System Settings** (Super Admin UI + `GET/PATCH /api/v1/system-settings`) **and** via **environment variable startup overrides** (`CAPTCHA_*`), matching the existing pattern used by `SMTP_*` and `SYSTEM_DEFAULT_LLM_*`.
- Store the CAPTCHA secret / API key Fernet-encrypted in `system_settings`, write-only through the API (`captchaSecretKeySet` read flag), and included in master-key rotation (`rotate_master_key`).
- Enforce verification **fail-closed** on `POST /api/v1/auth/signup` before throttling or sending email.
- Zero new Python or npm runtime dependencies.

### Non-Goals
- **AWS WAF CAPTCHA** — explicitly deferred (AWS WAF provides no standalone server-side verification API; it enforces tokens at a CloudFront/ALB/API Gateway Web ACL rather than in the application backend).
- CAPTCHA on `/login`, `/signup/complete`, or other endpoints (`/signup/complete` is already protected by a single-use 256-bit email confirmation token).
- Per-tenant CAPTCHA configuration (sign-up creates a new tenant and is strictly platform-scoped).
- Google Classic reCAPTCHA v2/v3 (`google.com/recaptcha/api/siteverify`) — Google Cloud reCAPTCHA Enterprise (`CreateAssessment`) is targeted instead.
- Self-hosted / offline proof-of-work CAPTCHA (e.g. ALTCHA).

### Anti-Goals
- Never expose `captcha_secret_key` (or raw decryption errors / upstream secret diagnostics) to any API response, public endpoint, or log line.
- Never silently fail open when CAPTCHA is enabled and verification fails, the secret key fails to decrypt, or the upstream provider API is unreachable.
- Never relax `BASE_CSP` on chat or authenticated routes (which display untrusted agent output).
- Never break existing sign-up deployments or e2e tests when `captcha_provider` is `none`.

## Constraints

- **Backend**: FastAPI + SQLModel + Alembic (`alembic` migrations run automatically on startup), `httpx` already available, mypy strict + Ruff enforced.
- **Frontend**: Next.js 16 + React 19.3 + TypeScript + Tailwind + react-hook-form + Zod (generated from `backend/openapi.yaml` via `pnpm generate:api`), Biome enforced.
- **CSP**: `frontend/src/lib/csp.ts` enforces `img-src 'self' data: blob:; media-src 'self' data: blob:` via `next.config.ts` on all pages except `/api-doc`. Any relaxation for CAPTCHA assets must be scoped strictly to `/signup`.
- **i18n & Manual**: All GUI strings must be added to all 6 locales (`en`, `ja`, `es`, `zh-CN`, `ko`, `fr`). User/operator manual pages (`website/docs/` and all 5 translations under `website/i18n/`) must be updated in the same change and pass `python website/scripts/check-translations.py`.
- **Documentation comments**: Google-style docstrings on Python modules/classes/public functions and JSDoc on exported TypeScript symbols.

## Approaches Considered

### Approach A (Selected): Shared flat columns on `system_settings` + direct `httpx` verifiers + zero-dependency official script loaders
- Store active provider and credentials in flat columns on `system_settings` (`captcha_provider`, `captcha_site_key`, `captcha_secret_key`, plus reCAPTCHA Enterprise fields `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score`), with `CAPTCHA_*` env var overrides at startup.
- Verify tokens in `backend/infrastructure/captcha.py` using `httpx.AsyncClient` directly against each provider's HTTPS endpoint (no new Python packages).
- Render widgets in `frontend/src/components/auth/captcha-widget.tsx` using small, self-contained `<script>` loaders calling each provider's official global JS API (`turnstile`, `hcaptcha`, `grecaptcha.enterprise`) with no third-party React wrapper packages.
- **Tradeoff**: Switching between providers requires re-entering keys (acceptable because a deployment rarely switches CAPTCHA vendors at runtime).

### Approach B (Rejected): Separate per-provider columns + third-party React wrapper packages
- Keep distinct site/secret key columns and env vars per provider (`turnstile_*`, `hcaptcha_*`, `recaptcha_*`), and pull in `@marsidev/react-turnstile` / `@hcaptcha/react-hcaptcha`.
- **Why rejected**: Triples the schema columns and env vars for credentials that are never used concurrently, adds React 19 peer-dependency churn, and still requires a custom loader for Google Cloud reCAPTCHA Enterprise.

### Approach C (Rejected): Approach A + Google Cloud official Python SDK (`google-cloud-recaptcha-enterprise`) with ADC/Service Account
- Authenticate to Google Cloud via `google-cloud-recaptcha-enterprise` (gRPC + ADC / Service Account JSON) instead of a GCP API Key over REST.
- **Why rejected**: Adds heavy gRPC/Protobuf dependencies to the backend container and makes configuration in the System Settings UI much heavier than entering a single API key.

## Design

### 1. Data Model & Migration (`backend/models/system_settings.py`)

Add two enums:
- `CaptchaProvider(StrEnum)`:
  - `none = "none"` (default — CAPTCHA disabled)
  - `turnstile = "turnstile"`
  - `hcaptcha = "hcaptcha"`
  - `recaptcha_enterprise = "recaptcha_enterprise"`
- `RecaptchaMode(StrEnum)`:
  - `checkbox = "checkbox"` (default — visible "I'm not a robot" widget)
  - `score = "score"` (invisible score-based execution on submit)

Constants:
- `DEFAULT_CAPTCHA_MIN_SCORE = 0.5`

New columns on `SystemSettings` (and corresponding optional fields on `SystemSettingsUpdate`):

| Column / Field | Type | Default | Notes |
|---|---|---|---|
| `captcha_provider` | `CaptchaProvider` (non-null in DB) | `CaptchaProvider.none` | Explicit `null` in PATCH is ignored (same rule as `default_tenant_llm_mode`) |
| `captcha_site_key` | `ShortText \| None` | `None` | Public site key; max 255 chars |
| `captcha_secret_key` | `str \| None` (update max 4096; table uncapped for Fernet ciphertext) | `None` | Write-only, Fernet-encrypted. Holds Turnstile Secret Key, hCaptcha Secret Key, or Google Cloud API Key. Same semantics as `smtp_password` / `llm_api_key`: omitted or `""` keeps stored value; explicit `null` clears it |
| `captcha_project_id` | `ShortText \| None` | `None` | Google Cloud project ID (required only when `captcha_provider == recaptcha_enterprise`) |
| `captcha_recaptcha_mode` | `RecaptchaMode` (non-null in DB) | `RecaptchaMode.checkbox` | Used only when `captcha_provider == recaptcha_enterprise`; explicit `null` in PATCH ignored |
| `captcha_min_score` | `float` (`ge=0.0, le=1.0`, non-null in DB) | `0.5` | Score threshold for `recaptcha_enterprise` in `score` mode; explicit `null` in PATCH ignored |

`SystemSettingsRead`:
- Excludes `captcha_secret_key`, exposes `captcha_secret_key_set: bool = False` (derived in `from_settings` alongside `smtp_password_set` and `llm_api_key_set`).
- Exposes `captcha_provider`, `captcha_site_key`, `captcha_project_id`, `captcha_recaptcha_mode`, `captcha_min_score`.

**Alembic migration**:
- Chain off the current Alembic head.
- Add all 6 columns to `system_settings` with `server_default` values for the 3 non-nullable columns (`captcha_provider='none'`, `captcha_recaptcha_mode='checkbox'`, `captcha_min_score=0.5`) so existing SQLite and PostgreSQL rows upgrade cleanly without data backfill.

### 2. Environment Variable Overrides & Master Key Rotation

**`backend/config.py`** (all optional, default `None`, added to `_blank_system_settings_env_is_unset` so blank values in compose/ConfigMap templates are treated as unset):
- `CAPTCHA_PROVIDER`: `none` | `turnstile` | `hcaptcha` | `recaptcha_enterprise`
- `CAPTCHA_SITE_KEY`: Public site key
- `CAPTCHA_SECRET_KEY`: Secret key (Turnstile / hCaptcha) or Google Cloud API key (reCAPTCHA Enterprise)
- `CAPTCHA_PROJECT_ID`: Google Cloud project ID (for `recaptcha_enterprise`)
- `CAPTCHA_RECAPTCHA_MODE`: `checkbox` | `score` (for `recaptcha_enterprise`)
- `CAPTCHA_MIN_SCORE`: Float in `0.0..1.0` (for `recaptcha_enterprise` in `score` mode)

**`backend/infrastructure/bootstrap.py`**:
- Add a `"CAPTCHA_*"` group to `_SYSTEM_SETTINGS_ENV_GROUPS` mapping the 6 `Settings` fields directly to `SystemSettingsUpdate`. Because each group validates and applies independently, invalid `CAPTCHA_*` env vars log a `WARNING` (never logging values) and leave existing settings untouched without affecting SMTP/LLM or crashing startup.
- Add `rotate(settings, "captcha_secret_key", "The CAPTCHA secret key")` in `rotate_master_key()`.

**`compose.demo.yml`** *(designer call)*:
- Forward optional `${CAPTCHA_PROVIDER:-}`, `${CAPTCHA_SITE_KEY:-}`, `${CAPTCHA_SECRET_KEY:-}`, `${CAPTCHA_PROJECT_ID:-}`, `${CAPTCHA_RECAPTCHA_MODE:-}`, and `${CAPTCHA_MIN_SCORE:-}` into `services.backend.environment` (matching `SMTP_*` and `MAX_TENANTS` in `compose.demo.yml`, which resets its database daily). Blank values are ignored by `_blank_system_settings_env_is_unset`, so deployments without CAPTCHA configured are unaffected. `compose.yml` stays unchanged (matching how it omits `SIGNUP_ENABLED` and `SMTP_*`).

**`.env.example`** (and `backend/.env.example` if present): document the commented `CAPTCHA_*` variables alongside existing System Settings overrides.

### 3. System Settings Service Validation & Resolution (`backend/services/system_settings.py`)

In `SystemSettingsService.update`:
- Apply the same write-only encryption handling for `captcha_secret_key` as `smtp_password`: non-empty string -> `cipher.encrypt(...)`; empty string `""` -> pop (keep stored); explicit `None` -> clear.
- Add `captcha_provider`, `captcha_recaptcha_mode`, `captcha_min_score` to the non-nullable ignore-null loop.
- Extend `_assert_usable(current, payload)` with merged-result validation for CAPTCHA:
  - When merged `captcha_provider == CaptchaProvider.none`: no required fields (allows staging keys before enabling, or disabling without clearing keys).
  - When merged `captcha_provider != CaptchaProvider.none`:
    - `captcha_site_key` is required -> else `SystemSettingsValidationError("captchaSiteKey is required when CAPTCHA is enabled")`
    - `captcha_secret_key` is required -> else `SystemSettingsValidationError("captchaSecretKey is required when CAPTCHA is enabled")`
    - If `captcha_provider == CaptchaProvider.recaptcha_enterprise`:
      - `captcha_project_id` is required -> else `SystemSettingsValidationError("captchaProjectId is required for Google Cloud reCAPTCHA Enterprise")`
    - *(Designer call)* If `current.captcha_provider != CaptchaProvider.none` and merged `captcha_provider != current.captcha_provider` (switching directly from one active provider to a different one): require both `captcha_site_key` and `captcha_secret_key` to be explicitly provided as non-empty values in the same update, so Provider A's stored credentials can never be silently paired with Provider B via API or partial `CAPTCHA_*` env overrides.

Add two read helpers on `SystemSettingsService`:
- `public_captcha() -> CaptchaPublicConfig | None`:
  - Returns `None` when settings row is missing or `captcha_provider == none` or required non-secret fields are incomplete (or `captcha_secret_key` is unset).
  - Returns `CaptchaPublicConfig(provider=..., site_key=..., recaptcha_mode=...)` (`recaptcha_mode` set only for `recaptcha_enterprise`, `None` for others). Never touches or exposes `captcha_secret_key`.
- `resolve_captcha() -> CaptchaConfig | None`:
  - Returns `None` when settings row is missing or `captcha_provider == none`.
  - Otherwise decrypts `captcha_secret_key`.
  - **Fail-closed on decryption failure or missing fields**: Unlike `resolve_smtp()` (which returns `None` to fall back to in-app notifications), if `captcha_provider != none` and the stored secret cannot be decrypted (e.g. Fernet key mismatch) or required fields are somehow missing, log an `ERROR` and raise `CaptchaUnavailableError` (HTTP 502) rather than returning `None` (which would silently bypass CAPTCHA).

### 4. Backend CAPTCHA Verifier (`backend/infrastructure/captcha.py`)

Introduce a clean, testable `CaptchaVerifier` class (registered as a singleton dependency `CaptchaVerifierDep` in `backend/dependencies/singletons.py`, mirroring `EmailSenderDep` / `OidcClientDep`):

- Data classes:
  - `CaptchaPublicConfig(BaseModel)` (camelCase): `provider: Literal["turnstile", "hcaptcha", "recaptcha_enterprise"]`, `site_key: str`, `recaptcha_mode: RecaptchaMode | None = None`
  - `CaptchaConfig(dataclass, frozen=True)`: `provider`, `site_key`, `secret_key`, `project_id`, `recaptcha_mode`, `min_score`
- Method: `async def verify(self, config: CaptchaConfig, token: str, *, remote_ip: str | None = None, user_agent: str | None = None) -> None`
- Client IP filtering *(designer call)*: before forwarding `remote_ip` as `remoteip` (Turnstile / hCaptcha) or `userIpAddress` (reCAPTCHA Enterprise), parse it with `ipaddress.ip_address(remote_ip)` and **omit it unless `addr.is_global` is `True`**. Behind a reverse proxy (Caddy in `compose.yml`/`compose.demo.yml`, or Next.js dev proxy) where `FORWARDED_ALLOW_IPS` is not configured, `request.client.host` is a private Docker or loopback address; omitting non-global IPs prevents poisoning risk scoring or triggering IP mismatch errors, while deployments that configure `FORWARDED_ALLOW_IPS` (documented in `operations/configuration.md`) automatically forward the visitor's real public IP.
- HTTP client: `httpx.AsyncClient(timeout=10.0)` per request (or injected transport/client for unit tests).
- Fixed action constant for reCAPTCHA Enterprise: `RECAPTCHA_SIGNUP_ACTION = "signup"`.
- Per-provider behavior:
  1. **Cloudflare Turnstile**:
     - `POST https://challenges.cloudflare.com/turnstile/v0/siteverify`
     - JSON body: `{"secret": config.secret_key, "response": token}` (+ `"remoteip": remote_ip` if provided).
     - Non-2xx or network/timeout/JSON error -> raise `CaptchaUnavailableError`.
     - If `body.get("success") is not True` -> log warning with `error-codes` (never token/secret) -> raise `CaptchaFailedError`.
  2. **hCaptcha**:
     - `POST https://api.hcaptcha.com/siteverify`
     - Form-encoded body (`application/x-www-form-urlencoded`): `secret`, `response`, `sitekey` (+ `remoteip` if provided).
     - Non-2xx or network/timeout/JSON error -> raise `CaptchaUnavailableError`.
     - If `body.get("success") is not True` -> log warning with `error-codes` -> raise `CaptchaFailedError`.
  3. **Google Cloud reCAPTCHA Enterprise**:
     - `POST https://recaptchaenterprise.googleapis.com/v1/projects/{quote(config.project_id, safe='')}/assessments`
     - Auth header or query param: pass API key via header `x-goog-api-key: config.secret_key` (preferred over `?key=` query param so the API key never appears in URLs, exception messages, or proxy logs).
     - JSON body:
       ```json
       {
         "event": {
           "token": "<token>",
           "siteKey": "<site_key>",
           "expectedAction": "signup",
           "userIpAddress": "<remote_ip if set>",
           "userAgent": "<user_agent if set>"
         }
       }
       ```
     - Non-2xx or network/timeout/JSON error -> log warning with HTTP status (never API key/token) -> raise `CaptchaUnavailableError`.
     - Check `tokenProperties.valid is True` and `tokenProperties.action == "signup"`. If false -> log warning with `invalidReason` / action mismatch -> raise `CaptchaFailedError`.
     - When `config.recaptcha_mode == RecaptchaMode.score`: also check `riskAnalysis.score >= config.min_score` (default `0.5`). If lower or missing -> log warning with score & threshold -> raise `CaptchaFailedError`.
     - (In `checkbox` mode, `tokenProperties.valid is True` and `action == "signup"` pass without rejecting legitimate users who solved a visual challenge on a borderline score.)

### 5. Errors, Sign-Up Service & Auth Router

**`backend/repositories/exceptions.py`**:
- `CaptchaFailedError(HttpMappedError)`:
  - `code = "CAPTCHA_FAILED"`, `http_status = 422`
  - Fixed message: `"CAPTCHA verification failed. Please try again."`
- `CaptchaUnavailableError(HttpMappedError)`:
  - `code = "CAPTCHA_UNAVAILABLE"`, `http_status = 502`
  - Fixed public message: `"CAPTCHA verification is temporarily unavailable. Please try again later."`
  - Overrides `log()` so internal transport/upstream details are logged server-side and never exposed to the client (matching `EmailSendError`).

**`backend/services/signup.py`**:
- `SignupRequest`: add optional field `captcha_token: str | None = Field(default=None, max_length=16384)`.
- `SignupService.__init__`: accept `captcha_verifier: CaptchaVerifier` (wired via `get_signup_service` in `backend/dependencies/service.py`).
- `SignupService.request(data, *, remote_ip: str | None = None, user_agent: str | None = None)`:
  - Order of checks:
    1. Check sign-up enabled & SMTP configured (`ForbiddenError` 403 if disabled).
    2. Check tenant capacity (`TenantLimitReachedError` 409 if full).
    3. Resolve CAPTCHA config via `system_settings.resolve_captcha()`. If not `None`:
       - If `not data.captcha_token or not data.captcha_token.strip()` -> raise `CaptchaFailedError` (422).
       - Call `await self._captcha.verify(captcha_config, data.captcha_token, remote_ip=remote_ip, user_agent=user_agent)`.
    4. Check per-email 1-minute throttle (`TooManySignupRequestsError` 429).
       - *Why CAPTCHA runs before the throttle*: a bot probing arbitrary addresses cannot trigger/discover per-address throttle responses without passing CAPTCHA first, and legitimate users who forgot to solve the CAPTCHA don't trip anything.
    5. Hash password, store `PendingSignup`, send confirmation email, commit.

**`backend/routers/auth.py`**:
- `LoginOptions`: add `captcha: CaptchaPublicConfig | None = None`.
- `GET /auth/login-options`: when `signup` is `True`, populate `captcha = await system_settings.public_captcha()`, else `None`.
- `POST /auth/signup`: accept `request: Request`, pass `remote_ip=request.client.host if request.client else None` and `user_agent=request.headers.get("user-agent")` to `service.request(...)`.

### 6. Frontend: System Settings UI (`frontend/src/app/(admin)/system-settings/page.tsx`)

Add a **CAPTCHA** section (matching the existing SMTP / LLM / Privacy Policy sections on the page, and `SsoSettingsFields`'s `SegmentedControl` pattern):
- Provider selector (`SegmentedControl` or radio/select — `SegmentedControl` with 4 concise options: **None**, **Cloudflare Turnstile**, **hCaptcha**, **reCAPTCHA Enterprise**; if too wide on narrow screens, allow wrapping or use the repo's standard `<Select>`). Let's leave exact control choice between `SegmentedControl` and `Select` to the builder based on `DESIGN.md` / responsive fit.
- When provider is not `none`, show:
  - **Site Key** (`Input`, required when enabled)
  - **Secret Key** / **API Key** (`PasswordInput`, write-only with `Saved — leave empty to keep it` placeholder when `captchaSecretKeySet` is true; label adapts to **API Key** for `recaptcha_enterprise` and **Secret Key** for Turnstile/hCaptcha)
  - For `recaptcha_enterprise` only:
    - **Google Cloud Project ID** (`Input`, required)
    - **Key Type** (`SegmentedControl`: **Checkbox** / **Score-based**)
    - When Key Type is **Score-based**: **Minimum Score** (`Input`, numeric `0.0`–`1.0`, default `0.5`, hint explaining higher = stricter)
- Include a **Clear CAPTCHA settings** action (or confirm dialog like **Clear SMTP settings**) that resets provider to `none` and sends `captchaSecretKey: null`, `captchaSiteKey: null`, `captchaProjectId: null`, `captchaRecaptchaMode: "checkbox"`, `captchaMinScore: 0.5`.
- Client-side Zod validation mirrors backend `_assert_usable` rules (taking `captchaSecretSet` into account, just like `passwordSet` for SMTP).
- Switching provider to `none` and saving disables CAPTCHA without wiping keys (matching `smtpEnabled`), while **Clear CAPTCHA settings** explicitly wipes stored keys.
- Note: switching from one active provider to another (e.g. `turnstile` -> `hcaptcha`) requires the operator to supply the new provider's site/secret keys (since keys are shared across columns); the UI can clear the displayed site key input or warn when switching between two non-`none` providers. Specifically: when the user changes provider between two distinct non-`none` providers, treat `captchaSecretSet` for validation as requiring a new secret key unless the provider matches the currently saved one! That prevents accidentally saving provider B with provider A's old encrypted secret.

### 7. Frontend: Sign-Up Page & `<CaptchaWidget>`

**New component**: `frontend/src/components/auth/captcha-widget.tsx`
- Props:
  - `config: CaptchaPublicConfig` (`provider`, `siteKey`, `recaptchaMode`)
  - `onTokenChange: (token: string | null) => void`
  - `resetKey: number` (incremented after failed submit to reset the widget and clear the token)
  - For `recaptcha_enterprise` in `score` mode: exposes an imperative `execute(): Promise<string>` handle (via `useImperativeHandle` / callback ref) so `SignupPage` fetches a fresh token at submit time (tokens expire in 2 minutes, so executing on submit avoids stale tokens while the user fills the form).
- Script loading:
  - Deduplicated promise-based `<script>` loader per provider URL:
    - Turnstile: `https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit`
    - hCaptcha: `https://js.hcaptcha.com/1/api.js?render=explicit`
    - reCAPTCHA Enterprise (checkbox): `https://www.google.com/recaptcha/enterprise.js?render=explicit`
    - reCAPTCHA Enterprise (score): `https://www.google.com/recaptcha/enterprise.js?render=${encodeURIComponent(siteKey)}`
  - Reads current document theme (`light` / `dark`) to pass to Turnstile / hCaptcha / reCAPTCHA checkbox widgets.
  - Cleans up widgets cleanly on unmount (`turnstile.remove`, `hcaptcha.remove`, container cleanup) and handles token expiry / error callbacks by calling `onTokenChange(null)`.
  - If the script fails to load (e.g. blocked by ad-blocker or offline), renders a clear inline error message in the card.

**`frontend/src/app/signup/page.tsx`**:
- Reads `captcha` from `getLoginOptions(window.location.hostname)`.
- When `captcha` is present:
  - Renders `<CaptchaWidget>` above the submit button.
  - For visible widget modes (`turnstile`, `hcaptcha`, `recaptcha_enterprise` + `checkbox`):
    - Keeps **Create account** disabled until a non-empty token is available (or allows clicking and validates — disabling until solved matches standard UX and prevents wasted requests; we'll disable while `!captchaToken` and show the widget clearly).
  - For invisible mode (`recaptcha_enterprise` + `score`):
    - On submit, calls `execute()` to obtain a fresh token before calling `signup({ ...form, captchaToken })`.
    - Note: Google's reCAPTCHA Enterprise badge appears automatically; no extra branding hack needed.
  - On any signup API error, increments `resetKey` and clears `captchaToken` so the user gets a fresh challenge (CAPTCHA tokens are single-use).

**CSP (`frontend/src/lib/csp.ts` & `frontend/next.config.ts`)**:
- Keep `BASE_CSP` unchanged for all routes except `/api-doc` and `/signup`.
- Add `SIGNUP_CSP` in `frontend/src/lib/csp.ts` extending `BASE_CSP`'s `img-src` with the three CAPTCHA provider origins (`https://challenges.cloudflare.com https://hcaptcha.com https://*.hcaptcha.com https://www.google.com https://www.gstatic.com`) while keeping `media-src 'self' data: blob:`.
- Update `frontend/next.config.ts` `headers()` regex from `/:path((?!api-doc$).*)` to `/:path((?!api-doc$|signup$).*)` and add a dedicated `source: '/signup'` entry with `SIGNUP_CSP`.

### 8. Testing, i18n, and Manual Site

- **Backend tests**:
  - `backend/tests/test_captcha.py`: unit tests for `CaptchaVerifier` covering all 3 providers (Turnstile, hCaptcha, reCAPTCHA Enterprise checkbox & score modes), success, rejection, action mismatch, score below threshold, HTTP non-2xx, network timeout, invalid JSON, `x-goog-api-key` header usage (and verifying API key is never in URL/logs).
  - `backend/tests/test_system_settings.py`: CRUD + partial update + write-only `captchaSecretKey` keep/clear semantics + `_assert_usable` validation for each provider + `CAPTCHA_*` env overrides + `rotate_master_key` re-encryption of `captcha_secret_key` + decryption-failure fail-closed behavior.
  - `backend/tests/test_signup.py`: `GET /auth/login-options` exposes `captcha` only when signup is enabled and CAPTCHA configured (never secret); `POST /auth/signup` passes when disabled, rejects missing/invalid token with 422 `CAPTCHA_FAILED`, rejects upstream failure with 502 `CAPTCHA_UNAVAILABLE`, verifies CAPTCHA before per-email throttle, succeeds with valid token.
- **Frontend tests**:
  - `frontend/src/components/auth/captcha-widget.test.tsx`: unit tests for Turnstile, hCaptcha, reCAPTCHA Enterprise checkbox & score modes (mocking global APIs, token callback, expiration, reset, script load failure).
  - `frontend/src/app/signup/page.test.tsx`: signup with no CAPTCHA, visible CAPTCHA (button disabled until solved, token sent, reset on error), score-based CAPTCHA (executes on submit, sends token).
  - `frontend/src/app/(admin)/system-settings/page.test.tsx`: CAPTCHA form fields, provider switching (including requiring a fresh secret when switching between two active providers), validation errors, saving & clearing CAPTCHA settings.
- **E2E tests** (`e2e/tests/account.e2e.ts`):
  - Existing signup tests continue passing with CAPTCHA off (`none`).
  - Add an e2e check verifying Super Admin can configure/clear CAPTCHA in System Settings (and validation rejects incomplete config), and verify `POST /api/v1/auth/signup` rejects a missing token with 422 when CAPTCHA is enabled (without calling external provider networks in CI), then restores `captchaProvider: "none"`.
- **i18n**:
  - Add keys under `systemSettings.captcha.*`, `signup.captcha.*`, `errors.CAPTCHA_FAILED`, and `errors.CAPTCHA_UNAVAILABLE` across all 6 message catalogs (`en`, `ja`, `es`, `zh-CN`, `ko`, `fr`).
- **Manual site** (all 6 languages + `check-translations.py`):
  - `website/docs/guides/system-settings.md`: add a **CAPTCHA** section documenting the fields and provider setup.
  - `website/docs/operations/configuration.md`: add `CAPTCHA_*` environment variables under **Sign-up** (or its own **CAPTCHA** subsection), and note that behind a reverse proxy `FORWARDED_ALLOW_IPS` lets CAPTCHA verification include the visitor's public IP for risk scoring.
  - `website/docs/getting-started/sign-up.md`: briefly note that a deployment may require completing a CAPTCHA before creating an account.

## Open Calls / Left to the Builder

- Exact Alembic revision ID and `down_revision` (determined from `alembic heads` at implementation time).
- Exact form control choice (`SegmentedControl` vs `Select`) for the 4-way CAPTCHA provider picker in `SystemSettingsPage`, following `DESIGN.md` responsive layout guidelines.
- Exact extraction of a `CaptchaSettingsFields` sub-component (mirroring `LlmSettingsFields` / `SsoSettingsFields`) to keep `SystemSettingsPage` readable.
- Exact TypeScript global ambient type declarations for `window.turnstile`, `window.hcaptcha`, and `window.grecaptcha`.
- Exact error message copy and translations across the 6 locales, matching existing glossary conventions in `frontend/README.md`.
