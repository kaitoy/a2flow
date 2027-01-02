# Pre-Configured Root TOTP Secret (`ROOT_TOTP_SECRET`) Design

Date: 2027-01-02
Status: Approved

## Intent & Why

The public demo deployment ([compose.demo.yml](../../../compose.demo.yml) and [scripts/create-demo-vm.sh](../../../scripts/create-demo-vm.sh)) drops `pgdata` every day at 18:00 UTC and re-seeds the database from scratch. Because two-factor authentication (TOTP) state (`users.totp_enabled`, `users.totp_secret`) lives in PostgreSQL, enabling MFA on `root` through the UI is lost on the next daily reset.

Adding an optional `ROOT_TOTP_SECRET` environment variable lets operators pre-configure `root`'s TOTP secret alongside `ROOT_PASSWORD`, so `root` boots with two-factor sign-in enabled and enrolled with the same authenticator app entry after every reset (and on fresh production deployments).

## Goals, Non-Goals, and Anti-Goals

### Goals
- Support an optional `ROOT_TOTP_SECRET` environment variable carrying a Base32 TOTP secret.
- Apply it only during initial `root` user seeding (`seed_root_user()`), matching `ROOT_PASSWORD`'s seed-only contract.
- Normalize common formatting (leading/trailing whitespace, spaces, hyphens, lowercase, trailing `=` padding) and validate strictly at startup (valid Base32, decoded key length >= 16 bytes / 128 bits per RFC 4226 §4), failing startup fast on invalid values.
- Encrypt the normalized secret with the deployment's master key (`get_secret_cipher().encrypt(...)`) before storing it in `users.totp_secret`, and set `users.totp_enabled = True`.
- Forward `ROOT_TOTP_SECRET` in Docker Compose and document it in `.env.example`, `backend/.env.example`, `compose.demo.yml`, and all six locales of the operator manual (`operations/configuration.md`).
- Zero new runtime dependencies and no database migrations.

### Non-Goals
- Seeding TOTP for the Default tenant's `admin` user (`ADMIN_TOTP_SECRET`) or any other user — `root` only.
- Overwriting an existing `root` user's TOTP settings on subsequent restarts when the database already has users.
- UI or API changes (existing TOTP verification, profile toggle, and master-key rotation already operate on `users.totp_enabled` and `users.totp_secret`).
- Preserving remembered-device cookies across daily resets (a reset creates a new `root` row with a new ID, password hash, and ciphertext, so entering one 6-digit code after a reset is expected).

### Anti-Goals
- Never log the value of `ROOT_TOTP_SECRET` or include it in validation error messages.
- Never fail open and boot `root` without MFA when `ROOT_TOTP_SECRET` is configured with an invalid value.

## Constraints

- **Backend**: FastAPI + SQLModel + Pydantic Settings (`backend/config.py`), Ruff + mypy strict enforced, Google-style docstrings on all new/modified public symbols.
- **Startup order**: `seed_root_user()` already runs after `seed_system_user()` and `rotate_master_key()` in `backend/main.py`, so `get_secret_cipher()` is ready when `seed_root_user()` encrypts the secret.
- **Manual**: Environment variables belong only in `website/docs/operations/configuration.md` and its five translations (`ja`, `es`, `zh-CN`, `ko`, `fr`), verified by `python website/scripts/check-translations.py`.

## Approaches Considered

### Approach A (Selected): `ROOT_TOTP_SECRET` (Base32) + fail-fast startup validation + seed-time encryption
- Read `ROOT_TOTP_SECRET` in `backend/config.py`, treat blank values as unset, validate Base32 and >= 128-bit key length at startup (raising `ValueError` on invalid input), and store `totp_enabled=True` + Fernet-encrypted `totp_secret` in `seed_root_user()`.
- **Tradeoff**: A typo in `.env` stops the backend from starting until fixed, which is preferable to silently exposing `root` without MFA on a public deployment.

### Approach B (Rejected): Warn-and-skip on invalid `ROOT_TOTP_SECRET`
- Log a `WARNING` and seed `root` with `totp_enabled=False` when the secret is malformed (matching `SMTP_*` / `CAPTCHA_*`).
- **Why rejected**: Fails open on a security control — a misconfigured secret would silently leave `root` protected by password alone.

### Approach C (Rejected): `ROOT_TOTP_ENABLED=true` boolean only (no secret)
- Seed `root` with `totp_enabled=True, totp_secret=None` so enrollment happens at first sign-in.
- **Why rejected**: Forces the operator to re-enroll an authenticator app after every daily reset, and allows whoever logs in first after a reset to enroll their own authenticator.

## Design

### 1. Secret Normalization & Validation (`backend/infrastructure/totp.py`)
- Add constant `MIN_SECRET_BYTES = 16` (128 bits, RFC 4226 §4 minimum; `generate_secret()` already produces 20 bytes / 160 bits).
- Add `normalize_secret(raw: str) -> str`:
  - Strip spaces, tabs, newlines, and hyphens; uppercase; remove trailing `=` padding.
  - Decode via `base64.b32decode(cleaned + "=" * (-len(cleaned) % 8), casefold=False)` (rejecting non-Base32 characters or invalid canonical padding).
  - Verify `len(decoded) >= MIN_SECRET_BYTES`.
  - Return the canonical unpadded uppercase Base32 string (`base64.b32encode(decoded).decode().rstrip("=")`).
  - On any failure, raise `ValueError` with a generic message that never echoes `raw`.

### 2. Configuration (`backend/config.py`)
- Add `root_totp_secret: str | None = None` to `Settings`.
- Add a `@field_validator("root_totp_secret", mode="before")` that:
  - Returns `None` when the value is `None` or a blank/whitespace-only string (so `${ROOT_TOTP_SECRET:-}` in Compose templates behaves as unset).
  - Calls `totp.normalize_secret(value)` for non-empty strings, letting `ValueError` propagate to abort startup (matching `APP_BASE_URL` fail-fast validation).

### 3. Seeding (`backend/infrastructure/bootstrap.py`)
- In `seed_root_user(session)`:
  - Read `totp_secret = get_settings().root_totp_secret`.
  - When set, construct `root` with `totp_enabled=True` and `totp_secret=get_secret_cipher().encrypt(totp_secret)`.
  - When unset (`None`), keep `totp_enabled=False` and `totp_secret=None`.
  - Existing skip guard (`any non-system user exists`) is unchanged, so an existing `root` user is never overwritten on restart.

### 4. Deployment & Documentation
- **`compose.yml`**: Forward `ROOT_TOTP_SECRET: ${ROOT_TOTP_SECRET:-}` under `services.backend.environment` beside `ROOT_PASSWORD` (`compose.demo.yml` layers on top of `compose.yml` and inherits it).
- **`compose.demo.yml`**: Document optional `ROOT_TOTP_SECRET` in the setup comment block alongside `ROOT_PASSWORD`.
- **`.env.example` & `backend/.env.example`**: Document `# ROOT_TOTP_SECRET=` under `# ---- Root user ----`, including how to generate a Base32 secret or reuse the setup key from an existing enrollment.
- **Operator manual**: Add `ROOT_TOTP_SECRET` to the **Seeded users** table in `website/docs/operations/configuration.md` and all five translations (`ja`, `es`, `zh-CN`, `ko`, `fr`).

## Left to the Builder

- Exact wording of error messages, docstrings, comments, and manual translations.
- Test organization across `backend/tests/test_totp.py` and `backend/tests/test_bootstrap.py` (covering `normalize_secret`, `Settings` validation/non-leakage, `seed_root_user()` with/without `ROOT_TOTP_SECRET`, idempotency against existing users, and end-to-end TOTP sign-in with the seeded `root` user).
