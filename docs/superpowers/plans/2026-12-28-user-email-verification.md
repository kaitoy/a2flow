# User Email Verification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mail admin-registered users a link that marks their email address verified.

**Architecture:** A new `EmailVerificationService` seals tokens, queues the mail on the outbound email queue, and redeems tokens. The user router calls it after a create or update; an unguarded auth route redeems the token from a public `/verify-email` page. No table or migration.

**Tech Stack:** FastAPI, SQLModel, Fernet (`SecretCipher`), Next.js 16, Vitest, Docusaurus, e2e.

**Spec:** `docs/superpowers/specs/2026-12-28-user-email-verification-design.md`

## Global Constraints

- Links are valid for 24 hours: `<APP_BASE_URL>/verify-email#<token>`, token without `=` padding.
- No log line contains the token or link.
- All prose is in English, except GUI catalogs and `website/i18n/`. GUI text goes in all six catalogs.
- Every new symbol has a doc comment. No new dependencies.
- Run Biome as `rtk proxy pnpm exec biome ci ./src`.

## Review Focus

- The address changes after the mail went out: the old link must fail (Task 1).
- Another sealed value under the same key, such as a TOTP cookie, is submitted as a token: it must fail, not 500 (Task 1).
- A garbage, empty or non-ASCII token: 422, not 500 (Task 1).
- The edit form is saved with an unchanged address: the flag stays and no mail goes out (Tasks 1 and 2).
- A super admin with no tenant selected creates or resends: the mail is queued under the target user's tenant, not refused (Task 1).

---

### Task 1: Backend

**Files:**
- Create: `backend/services/email_verification.py`, `backend/tests/test_email_verification.py`
- Modify: `backend/services/user.py` (`update`), `backend/repositories/user.py`, `backend/repositories/exceptions.py`, `backend/models/user.py`, `backend/dependencies/service.py`, `backend/routers/user.py`, `backend/routers/auth.py`, `backend/openapi.yaml` (generated), `backend/README.md`, `.claude/rules/backend-patterns.md` (error table)

**Interfaces (produced):**
- `models/user.py`: `class UserWriteRead(UserRead)` adding `verification_email_queued: bool = False`, the response of `POST /users` and `PATCH /users/{id}`
- `UserRepository.mark_email_verified(user_id: str, email: str) -> bool`: one conditional `UPDATE` matching id, exact email and `deleted_at IS NULL`; sets `updated_by` to the user; true when a row matched
- `EmailVerificationService(session: AsyncSession, users: UserRepository, system_settings: SystemSettingsService)`:
  - `async notify(user: User, *, acting_user_id: str) -> bool`: stages the mail through `SqlOutboundEmailRepository(session, tenant_id=user.tenant_id)` and commits; false when verified, a service account, tenant-less or unconfigured
  - `async resend(user: User, *, acting_user_id: str) -> None`: `UserValidationError` in the cases `notify` returns false
  - `async confirm(token: str) -> None`: `InvalidEmailVerificationLinkError` on any failure
- `InvalidEmailVerificationLinkError`: code `INVALID_EMAIL_VERIFICATION_LINK`, HTTP 422
- `POST /users/{user_id}/verification-email` (`_requires_admin`, `data: null`), which loads the user through `UserService.get`
- `POST /auth/verify-email` with `{ token }` (unguarded, `data: null`)

- [ ] **Step 1: Write the failing tests** in `test_email_verification.py`, over HTTP as an admin, with a stub `SystemSettingsService` and reading mail from `outbound_emails`:
  - `test_create_mails_a_link_that_verifies`: `verificationEmailQueued` is true; the token in the mail has no `=`; redeeming it without a session gives 200 and `emailVerified` true; redeeming it again gives 200
  - `test_create_skips`, parametrized over `emailVerified: true`, a service account, a super admin, no SMTP, and no `APP_BASE_URL`: false, nothing queued
  - `test_mail_is_queued_under_the_users_tenant`: a super admin sends no `X-Tenant-Id`; the row has the user's `tenant_id`
  - `test_address_change_clears_the_flag_and_mails_the_new_address`
  - `test_address_change_with_explicit_true_is_kept`: nothing queued, flag true
  - `test_same_address_sends_nothing`: flag kept for a verified user; nothing queued for an unverified one either
  - `test_old_link_fails_after_address_change`
  - `test_bad_tokens`, parametrized over `""`, `"garbage"`, `"é"`, a token sealed for another purpose, and one older than 24 hours: 422 `INVALID_EMAIL_VERIFICATION_LINK`
  - `test_deleted_user_link_fails`, using a soft-deleted user
  - `test_resend`: sends for an unverified user; 422 `INVALID_USER` for a verified one; 403 for a non-admin; 404 for another tenant's user
- [ ] **Step 2: Run them.** `cd backend && uv run pytest tests/test_email_verification.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Reuse `_seal` / `_unseal` from `services/auth.py`: rename them `seal` / `unseal`, move them to `infrastructure/secret_cipher.py`, and update their callers.
  - `UserService.update` sets `email_verified` to `False` when `email` differs from the target's and the request leaves `email_verified` out.
  - The PATCH route reads the address through `service.get` before updating, and calls `notify` only if it changed; otherwise it reports false.
- [ ] **Step 4: Run** the new tests, then in parallel `uv run pytest -q -n auto`, `uv run mypy .` and `uv run ruff check .`. Expected: all pass.
- [ ] **Step 5: Regenerate and document.** `uv run python -m scripts.export_openapi`; add the flow to `backend/README.md` after self-service sign-up, and a row to the error table.
- [ ] **Step 6: Commit** `feat(backend): verify admin-registered users' email addresses`.

### Task 2: Frontend

**Files:**
- Create: `frontend/src/app/verify-email/page.tsx`, `frontend/src/app/verify-email/page.test.tsx`
- Modify: `frontend/src/lib/api.ts`, `frontend/src/proxy.ts`, `frontend/src/proxy.test.ts`, `frontend/src/app/(admin)/users/new/page.tsx`, `frontend/src/app/(admin)/users/[userId]/page.tsx` and both their tests, `frontend/src/test/msw/handlers.ts`, `frontend/src/i18n/messages/{en,ja,es,zh-CN,ko,fr}.ts`

**Interfaces:**
- Consumes: Task 1's routes and `verificationEmailQueued`
- Produces: `verifyEmail(token: string): Promise<void>`, `sendVerificationEmail(userId: string): Promise<void>`; test ids `verify-email-submit`, `verify-email-done`, `verify-email-no-token`, `user-send-verification-email`

- [ ] **Step 1: Regenerate the bindings.** `pnpm openapi-ts`.
- [ ] **Step 2: Write the failing tests.**
  - `/verify-email`: posts the fragment's token only after the button press, then shows `verify-email-done`; without a token shows `verify-email-no-token`
  - Proxy: `/verify-email` passes with and without a session
  - New user: when a mail was queued the success toast says so; otherwise it is today's toast
  - User detail: editing the address unticks **Email verified**, and ticking it again submits `true`; saving an unchanged address submits the flag as loaded; the button shows only when the saved user is unverified, the viewer can edit, it is not a service account, and it has a tenant; pressing it posts and shows a success toast
- [ ] **Step 3: Run them.** `pnpm test --run src/app/verify-email src/proxy.test.ts "src/app/(admin)/users"`. Expected: FAIL.
- [ ] **Step 4: Implement.** Model the page on `signup/verify/page.tsx` (`AuthCard`, `useAsyncAction`); when done, it links to `/`. The send button mails the saved address, so disable it while the address field has unsaved edits. Add `errors.INVALID_EMAIL_VERIFICATION_LINK` to every catalog.
- [ ] **Step 5: Run in parallel** `pnpm test --run`, `rtk proxy pnpm exec biome ci ./src` and `pnpm build`. Expected: all pass.
- [ ] **Step 6: Commit** `feat(frontend): add email verification page and resend button`.

### Task 3: Manual and e2e

**Files:**
- Modify: `website/docs/guides/users-and-groups.md`, `website/docs/guides/notifications.md`, `website/docs/operations/configuration.md` (what `APP_BASE_URL` is for), the same three pages in all five locales, `e2e/tests/users-groups.e2e.ts`, `CONTRIBUTING.md` (the e2e table row)

- [ ] **Step 1: Write the e2e test** `a registered user verifies their address through the mailed link`: create a user in the form as an admin, read the link with `waitForMail` / `linkIn`, open it with cleared state, press the button, and check `emailVerified` through the API. Then change the address and check that the flag clears and the old link is refused.
- [ ] **Step 2: Write the manual.** Add an "Email verification" section with `{#email-verification}` to the users guide covering the spec's Behavior list, and link to it from the **Email verified** row and from the notifications page.
- [ ] **Step 3: Verify in parallel** `python website/scripts/check-translations.py`, `cd website && pnpm build`, and the e2e file as `CONTRIBUTING.md` describes. On Windows read `junit.xml` for the result, and stop only the servers this run started.
- [ ] **Step 4: Commit** `docs,test: document user email verification and add e2e coverage`.
