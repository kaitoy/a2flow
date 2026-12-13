# A2Flow Backend

A Google ADK agent with [A2UI](https://a2ui.org/) support. Accepts prompts via HTTP POST and streams responses as AG-UI SSE events. The agent can return plain text or structured A2UI surfaces for rich UI rendering.

## Requirements

Python and [uv](https://docs.astral.sh/uv/) are pinned in [mise.toml](../mise.toml) and installed by `mise install` — see [Quick start](../README.md#0-toolchain-mise). Without mise, install Python 3.11+ and uv by hand.

`uv sync` resolves the interpreter from `PATH` (`python-preference = "only-system"` in [pyproject.toml](pyproject.toml)) rather than downloading its own, so `backend/.venv` uses the Python version mise pins.

## A2UI support

A2UI rendering is handled entirely on the frontend by `@ag-ui/a2ui-middleware`. The middleware injects the `render_a2ui` tool into each `RunAgentInput` before it reaches the backend. The backend agent uses `AGUIToolset` (from `ag-ui-adk`) as a placeholder; the `ag-ui-adk` bridge replaces it at runtime with a `ClientProxyToolset` that exposes the frontend-injected tools to the LLM. When the LLM calls `render_a2ui`, the bridge streams `TOOL_CALL_*` events which the middleware converts into `ACTIVITY_SNAPSHOT` events on the client side.

The middleware also sets `forwardedProps.injectA2UITool`, which `ag-ui-adk` 0.7.0+ treats as the opt-in for its own server-side A2UI generation (dropping `render_a2ui` in favour of a `generate_a2ui` sub-agent). A2Flow deliberately opts out: `with_user_id` (`infrastructure/agent.py`) strips the flag so the frontend-rendered path stays in effect. See [docs/a2ui-flow.md](../docs/a2ui-flow.md).

## Setup

```bash
# Install dependencies
cd backend && uv sync

# Create environment file
cp .env.example .env
# Edit backend/.env to configure your API key and model
```

## Configuration

Every environment variable the backend reads is documented in the manual, and
[.env.example](.env.example) is the annotated template:

| | |
|---|---|
| [LLM configuration](https://kaitoy.github.io/a2flow/docs/getting-started/llm-configuration) | `SYSTEM_DEFAULT_LLM_MODEL`, `SYSTEM_DEFAULT_LLM_API_KEY` and the provider API keys |
| [Configuration reference](https://kaitoy.github.io/a2flow/docs/operations/configuration) | Server settings, the agent skill store, secret management, the database, the seeded users, session lifetime, CORS |
| [Demo data](https://kaitoy.github.io/a2flow/docs/getting-started/demo-data) | The records an admin loads into a tenant from Admin Settings (`/api/v1/demo-data`); the `DEMO_*` credentials only the Default tenant receives are in the configuration reference |
| [Horizontal scaling](https://kaitoy.github.io/a2flow/docs/operations/scaling) | What running more than one replica requires |
| [Deployment](https://kaitoy.github.io/a2flow/docs/operations/deployment) | Reverse proxy and load balancer settings |

What follows is the part of the request path that is implementation detail
rather than configuration.

## Authentication

All API routes except `POST /api/v1/auth/login`, `POST /api/v1/auth/login/totp`, `GET /api/v1/auth/login-options`, the SSO redirects (`GET /api/v1/auth/sso/start`, `GET /api/v1/auth/oidc/callback`, `POST /api/v1/auth/saml/acs`) and `GET /api/v1/health` require an authenticated session or a personal access token (below). Session authentication is cookie-based and backed by the `auth_sessions` table.

**Flow**

1. `POST /api/v1/auth/login` with `{ "username", "password", "tenantName"? }`. `tenantName` disambiguates a tenant-scoped user's username (unique only within its tenant) and must be omitted for a platform-scoped user (e.g. `root`). On success the response sets two cookies and returns the current user (without the password hash):
   - `a2flow_session` — HttpOnly, `SameSite=Lax` opaque session token. Only its SHA-256 hash is stored server-side.
   - `a2flow_csrf` — readable (non-HttpOnly), `SameSite=Lax` CSRF token.
2. The browser sends both cookies automatically on subsequent requests. For state-changing requests (`POST`/`PUT`/`PATCH`/`DELETE`) the client must echo the CSRF cookie value in the `X-CSRF-Token` header (double-submit cookie defense). A mismatch or missing header returns `403 CSRF_FAILED`.
3. `GET /api/v1/auth/me` returns the current user; `POST /api/v1/auth/logout` revokes the session and clears the cookies.

A missing or invalid session returns `401 UNAUTHENTICATED`.

**Password change.** `POST /api/v1/auth/password` with `{ "currentPassword", "newPassword" }` (CSRF-checked) replaces the signed-in user's own password and returns the updated user. The calling session stays signed in; every other session of the user is revoked. A wrong current password is `422 INVALID_CURRENT_PASSWORD` and counts towards the sign-in lockout below (same `tenant/username` key, so it can be `429 TOO_MANY_LOGIN_ATTEMPTS` too); reusing the current one is `422 PASSWORD_UNCHANGED`; an SSO-only account or an active impersonation is `403 FORBIDDEN`.

A password an admin chose — on `POST /users`, or a `PATCH /users/{id}` that sets someone else's password — sets `users.must_change_password` (`mustChangePassword` on the user read view; `hasPassword` tells an SSO-only account apart). While it is set, `require_password_changed` (`dependencies/auth.py`, part of every resource router's guard in `routers/__init__.py`) answers `403 PASSWORD_CHANGE_REQUIRED`; the `/auth/*` routes stay open, and a successful password change clears it. It checks the real session user, so impersonating such a user is unaffected. Seeded, demo, signed-up, and SSO-provisioned users never get it.

**Two-factor sign-in (TOTP).** A password sign-in needs an authenticator code too when the user's `users.totp_enabled` is set (by an admin through `PATCH /users/{id}` `totpEnabled`, or by the user through `PUT /api/v1/auth/totp` with `{ "enabled", "password" }`, CSRF-checked) or their tenant's `tenants.require_totp` is (`PATCH /api/v1/admin-settings` `requireTotp`, or `PATCH /tenants/{id}`). Then `POST /auth/login` sets no session: it returns `{ user: null, totpChallenge: { mode, otpauthUri, secret } }` and an HttpOnly `a2flow_totp` cookie (Fernet under the master key, `Max-Age=300`, `Path` the code route's) carrying the user id and, in `enroll` mode, a freshly generated secret. `POST /auth/login/totp` with `{ "code" }` checks it (`infrastructure/totp.py`: RFC 6238, SHA-1, 6 digits, 30 s, one step of drift), stores an enrolled secret encrypted under the master key (`users.totp_secret`, re-encrypted by `rotate_master_key`), records the step in `users.totp_last_step` so a code cannot be replayed, and sets the session cookies. A wrong code is `422 INVALID_TOTP_CODE`; a missing or expired challenge is `401 UNAUTHENTICATED`. Both steps count against the sign-in lockout, and the password step's failure is only cleared once the code is accepted, so knowing the password never resets a code guesser's count. Turning two-factor off — by the user (refused with `403` while the tenant requires it) or an admin — also forgets the registered app, which is how a lost phone is reset. `GET /auth/me` reports `totpRequiredByTenant`. SSO sign-ins and sign-up skip the second factor.

**Single sign-on (OIDC or SAML).** A tenant with SSO configured can sign users in through its identity provider, over the one protocol `tenants.sso_protocol` names. Every route is an unguarded browser redirect (no envelope), declared in `routers/auth.py`. `services/sso_login.py` looks the tenant up and starts its protocol's flow; `services/oidc_login.py` and `services/saml_login.py` each verify an identity and hand OIDC-shaped claims to `services/sso.py::SsoAccountResolver`, which resolves the account (subject in `users.sso_subject`, then trusted e-mail, then creation) and syncs IdP-mapped groups the same way for both:

- `GET /api/v1/auth/sso/start?tenant=<name>[&subdomain=true][&next=<path>]` — the sign-in ends where it started, and the callback returns the browser to `next` (`services.sso.safe_next_path` lets only a path on this site through, else `/`; it rides in the state cookie): on `APP_BASE_URL`, or with `subdomain` on the tenant's own subdomain of it (`Settings.tenant_origin`). If that origin names another origin (scheme, host, port) than the request's, redirects to the same path and query on that origin first (adding `hop=1`), so the state cookie is set where the provider will call back. The hop happens at most once: a request that carries `hop` skips the comparison, so a backend that never sees the public origin cannot cause a redirect loop. Otherwise redirects to the provider (`302`). With OIDC, to its authorization URL, setting `a2flow_oidc_state`: carrying the redirect URI it sent (the callback repeats it in the token exchange), encrypted, `HttpOnly`, `SameSite=Lax`, `Max-Age=600` (`Secure` per `SESSION_COOKIE_SECURE`), with `Path` equal to the callback's mounted path so it is sent nowhere else. With SAML, to the IdP's HTTP-Redirect `SingleSignOnService` carrying an unsigned AuthnRequest, setting `a2flow_saml_state` (tenant id, request `ID`, ACS URL, `next`; `Path` the ACS's). That cookie is `SameSite=None; Secure` whatever `SESSION_COOKIE_SECURE` says, because the IdP returns by a cross-site POST, on which a `Lax` cookie is not sent; browsers accept it from `http://localhost` too.
- `GET /api/v1/auth/oidc/callback?code&state&error` — on success sets the `a2flow_session` and `a2flow_csrf` cookies and redirects to the `next` path `start` was given (`/` without one); on any refusal redirects to `/login?sso_error=<code>` (plus `&next=` read back from the state cookie, readable even once expired; `start`'s refusals carry its own `next` the same way) with `code` one of `unavailable`, `failed`, `account_disabled`, `not_permitted`. The state cookie is deleted either way. An unexpected exception is logged under the request id and reported as `failed`; `start` reports one as `unavailable`.
- `POST /api/v1/auth/saml/acs` (form field `SAMLResponse`) — the SAML Assertion Consumer Service; answers `303` and otherwise behaves like the OIDC callback. `infrastructure/saml.py::validate_response` parses with entity resolution off, refuses a `DOCTYPE` and `EncryptedAssertion`, verifies the signature with `signxml` against the certificates in the pasted metadata only (HMAC and SHA-1 refused), reads only the subtree the signature covers (`signed_xml`) and requires exactly one `Assertion` anywhere in the document (XML signature wrapping), then checks the issuer, the `Conditions` window and audience (the tenant's SP entity ID, `APP_BASE_URL/api/v1/auth/saml/<tenant>`), and a bearer `SubjectConfirmationData` whose `Recipient` and `InResponseTo` match the ACS URL and request `ID` from the state cookie. That binding is what stops a response from being injected into another browser, so IdP-initiated responses (no cookie) are refused; replay in the same browser is stopped by `saml_used_requests`, where `SamlLoginService.complete` marks each request `ID` answered (primary key, kept for the state cookie's 10-minute life) before minting the session. A `transient` `NameID` is refused, since the `NameID` becomes `sub` and links the account for good; the AuthnRequest names no `NameIDPolicy` format, because an IdP set to send e-mail addresses may reject a request for persistent ones; e-mail, names and groups come from the attributes (`email`/`mail`/the Entra and AD FS claim URIs, …; groups under `tenants.sso_groups_claim`; Entra's `groups.link` counts as an overage). SAML has no `email_verified`, so linking by e-mail needs `sso_trust_email`.

**Tenant subdomains.** Every tenant can also be reached at `<tenant name>.<APP_BASE_URL host>` (same scheme and port) wherever DNS routes it; there is no setting. `Settings.tenant_origin` builds that origin and returns `None` when `APP_BASE_URL` is unset, its host is an IP address, or the name is not a valid tenant slug, so `start?subdomain=true` can never steer the hop to another host. `GET /api/v1/auth/login-options?host=<hostname>` returns `{ tenantName, sso, signup }` for the login page: `tenantName` is the leading label of such a host whether or not that tenant exists, and `sso` is true only for an enabled tenant with a complete SSO setup — the only thing it reveals, which the page's auto-redirect reveals anyway. The host is a query parameter because the dev rewrite proxy (`frontend/src/proxy.ts`) does not keep `Host`. The login page goes straight to `sso/start?subdomain=true` when `sso` is true, unless the URL carries `sso_error`, which would otherwise loop, or `local`, which opens the password fields at once for an account without an IdP identity. Signing out lands on the frontend's `/signed-out` page instead of `/login`, so it never bounces off the IdP's live session straight back in. A tenant therefore has two redirect URIs — `oidcRedirectUri` and `oidcSubdomainRedirectUri` in `GET /api/v1/admin-settings`, or for SAML `samlAcsUrl` and `samlSubdomainAcsUrl` next to `samlSpEntityId` — and its IdP must allow the second only if its users use the subdomain; the session cookie (host-only, no `Domain`) lands on the host the sign-in started at.

Behind a reverse proxy, the origin comparison uses `request.base_url`, so uvicorn's `--proxy-headers` / forwarded-allow-ips settings decide it; the routes do not read `X-Forwarded-*` themselves. The backend must see the public origin (trusted proxy headers) for the hop to be skipped; otherwise every sign-in costs one extra redirect.

Failed logins are throttled (`services/auth.py`): `Tenant.login_max_failures` failures for one `tenant/username` within `Tenant.login_lockout_minutes` (defaults 5 / 15, also used for platform-scoped accounts and unknown tenants; edited by the tenant's `admin` through `GET`/`PATCH /api/v1/admin-settings`, which act on `CurrentTenantIdDep`), make `POST /api/v1/auth/login` return `429 TOO_MANY_LOGIN_ATTEMPTS` before the password is checked, until the oldest counted failure leaves that window. Unknown usernames count the same way, so a lockout reveals nothing about existence; a success clears the count. Failures are rows in `login_failures`, shared by every replica and pruned on each insert. There is deliberately no per-client-address limit.

**Self-service sign-up** (`services/signup.py`) is two unguarded calls. `POST /api/v1/auth/signup` stores the form in `pending_signups` (password already bcrypt-hashed, only the SHA-256 of a random token kept) and mails `<APP_BASE_URL>/signup/verify#<token>` straight through the SMTP relay (`SmtpEmailSender.send`, as the System Settings test send does) -- not through the outbound email queue, whose rows belong to a tenant and there is none yet. The row is committed only after the send succeeds, so a relay failure (`502 EMAIL_SEND_FAILED`) leaves nothing behind. One address gets one mail per minute (`429 TOO_MANY_SIGNUP_REQUESTS`); expired rows are pruned on each request. `POST /api/v1/auth/signup/complete` with `{ token }` creates the tenant (named `<username slug>-<6 hex>`, retried on a name clash) and its `admin` user with `emailVerified: true` in one transaction, deletes the pending row, and sets the session cookies like `/auth/login`; an unknown, used, or expired token is `422 INVALID_SIGNUP_LINK`. The token rides in the URL fragment so it never reaches a server log, and the page completes only on a button press so a mail scanner that opens the link cannot. Sign-up is available -- and `login-options` reports `signup: true` on the main host -- only with `SIGNUP_ENABLED`, `APP_BASE_URL`, and a usable SMTP configuration all present.

`auth_sessions` is pruned the same way: each login deletes the sessions already past the idle timeout (`SESSION_IDLE_TIMEOUT_SECONDS`), so a browser that never returns does not leave its row behind forever.

Sessions use a sliding idle timeout, and the cookies themselves are session cookies (no `Max-Age`/`Expires`), so they are also cleared when the browser closes. `SESSION_IDLE_TIMEOUT_SECONDS` and `SESSION_COOKIE_SECURE` are documented under [Session lifetime](https://kaitoy.github.io/a2flow/docs/operations/configuration#session-lifetime).

The frontend reaches the backend through a same-origin Next.js rewrite (`/api/*`), so the cookies are first-party and `SameSite=Lax` applies cleanly. Log in with the seeded `root` or Default-tenant `admin` user (see [Seeded users](https://kaitoy.github.io/a2flow/docs/operations/configuration#seeded-users)) on first run.

**Impersonation.** A signed-in `admin`/`super_admin` can act as another user via a request header, `X-Impersonate-User-Id`, rather than a second session — the real session cookie never changes, so stopping never requires re-authenticating. `get_current_user` (`dependencies/auth.py`) re-validates the header on **every** request carrying it (not just when impersonation starts): it resolves the real session identity first (`RealUserDep` / `get_session_user`), then, if the header names a user with an open, still-valid impersonation, returns that user as the *effective* identity instead — which is what `CurrentUserDep`/`CurrentUserIdDep`/`CurrentTenantIdDep` resolve to everywhere else in the app, so authorization, tenant scoping, and `createdBy`/`updatedBy` audit fields all transparently apply to the impersonated user with no other code changes. An invalid or stale header (target since disabled, promoted, or already stopped elsewhere) is never an error — it silently falls back to the real user, since the frontend attaches a persisted selection starting with the very first `/auth/me` call on page load, and failing that call would otherwise boot a legitimate admin out of the whole app over a merely stale local selection.

- `POST /api/v1/auth/impersonate` — body `{ "targetUserId" }`; starts impersonating, opening an `impersonation_events` row. A `super_admin` may target any user platform-wide; an `admin` only within their own tenant (a cross-tenant target id returns `404 NOT_FOUND`, not `403`, so its existence in another tenant is never confirmed). Targeting a `super_admin`, the caller themself, a disabled/soft-deleted user, or the seeded system user returns `403 FORBIDDEN` — as does targeting an `admin`, unless the caller is themself a `super_admin`.
- `DELETE /api/v1/auth/impersonate` — stops impersonating, closing the open `impersonation_events` row; a no-op (never an error) if nothing is open.
- `GET /api/v1/auth/me` returns `{ "user", "impersonatedBy" }`: `user` is the effective (possibly impersonated) identity, and `impersonatedBy` is the real actor whenever it differs from `user` — `null` otherwise. The frontend uses a `null` `impersonatedBy` to self-heal a stale local impersonation selection.

**Personal access tokens (PAT).** An API client authenticates without a session by sending a token in the `X-A2FLOW-ACCESS-TOKEN` header. `dependencies/auth.py::get_session_user` looks it up by its SHA-256 (`repositories/personal_access_token_auth.py`, the one unscoped lookup — no tenant is known yet) and resolves the token's owner in place of the session user, so roles, group roles, tenant scope, access-control tags and audit fields all apply to the owner unchanged; the cookie is then not read at all. On top of that, the request must lie within the token's `scopes`, a map of resource (the path segment after `/api/v1/`) to `read` (safe methods) or `write` (anything, reads included), checked in the same function so every route is covered — `/auth/*` and `/personal-access-tokens` too, which are not grantable (`PatResource` in `models/personal_access_token.py`), so a token can never mint a wider one. A token request skips CSRF (a header is not an ambient credential), ignores `X-Impersonate-User-Id`, and passes `require_password_changed`. A token is refused (`401`) once past `expiresAt` (null: never expires) or once its owner is disabled, deleted or in a disabled tenant (`services/auth.py::account_active`, the rule sessions use); a scope miss is `403 FORBIDDEN`. Deleting a user deletes their tokens (`ON DELETE CASCADE`, or explicitly in `SqlUserRepository.delete`'s soft-delete branch). `last_used_at` is written at most once a minute.

`GET`/`POST /api/v1/personal-access-tokens` and `DELETE /api/v1/personal-access-tokens/{id}` manage tokens, under ownership rules in `services/personal_access_token.py` rather than a role gate: an `admin` (effective role) lists and revokes every token and issues to any user of the tenant except another admin (effective roles; only a `super_admin` may, the rule impersonation applies too, since a token acts as its owner); anyone else sees and revokes only their own, and issues themselves one only while the tenant's `tenants.allow_user_pats` is on (`PATCH /api/v1/admin-settings` or `/tenants/{id}` `allowUserPats`; `GET /auth/me` reports `userPatsAllowedByTenant`). Turning it off stops new self-issued tokens only. The router is mounted without `require_password_changed`, so a user who must change their password can still issue one. The raw token (`a2fpat_` + 32 random bytes) appears only in the create response; the table keeps its hash and the first 11 characters (`tokenPrefix`) for display.

**Service accounts.** `users.service_account` (create-only) marks a user that can never sign in — `services/auth.py` refuses it for password and TOTP sign-in and sessions, and `services/sso.py` never links one by e-mail — and acts only through personal access tokens. `UserService` rejects a password, `totpEnabled`, or `super_admin` for one (`422 INVALID_USER`), and creates it without `must_change_password`; an ordinary user still needs a password, which `UserCreate` therefore carries as optional.

## Authorization (roles)

Authenticated users additionally hold **roles** (`users.roles`, a JSON list of `super_admin` / `admin` / `developer` / `reviewer` / `requester` / `approver`) that gate the write endpoints. `super_admin` bypasses every route-level role gate; the seeded `root` user holds it. Two ownership-layer checks are a deliberate exception — see the bullet below. See the [Roles and authorization](https://kaitoy.github.io/a2flow/docs/concepts/authorization) chapter of the manual for the full matrix.

**Effective roles.** A role reaches a user either directly (the `users.roles` column) or through a [user group](#user-groups) they belong to, and authorization uses the **union** of the two. That union is resolved per request by `dependencies/auth.py`'s `get_effective_roles` (backed by `repositories/effective_roles.py`, one indexed join) and handed to `models/user.py`'s `has_any_role`. Nothing is denormalized onto `users`, so there is no cache to invalidate and a membership change cannot leave a stale grant behind — the trade the alternative would have made is a *fail-open* one, which is why it was not taken.

`has_any_role` takes a **role collection rather than a `User`** on purpose: each call site has to state whether it means the direct grants or the effective ones, and `mypy --strict` rejects passing the user object by mistake. Checks that only ask about `super_admin` deliberately keep reading `user.roles` — a group can never grant that role, so the two are equivalent there, and reading the column stays correct even if that invariant were ever weakened. Every other check uses the effective set, including the two that inspect a *third-party* user: `infrastructure/approval_tools.py`'s approver eligibility and `services/impersonation.py`'s target eligibility (where ignoring inherited roles would let a plain admin impersonate a group-inherited admin — exactly the escalation that rule exists to block).

Two enforcement points:

- **Route dependency** — `require_roles(...)` (`dependencies/authz.py`) is attached per route (e.g. `dependencies=[Depends(require_roles(Role.developer))]`) on the create/update/delete handlers and on `POST /workflows/{id}/execute`. `GET` routes are not gated. `DELETE /workflow-executions/{id}` uses this same mechanism (`require_roles(Role.admin)`), restricting deletion to admins and super admins regardless of who initiated the execution. `POST /api/v1/auth/impersonate` uses a narrower variant, `require_actor_roles(...)`, checked against the real actor (`RealUserDep`) rather than the possibly-impersonated `CurrentUserDep`: gating it the ordinary way would mean every request while impersonating — including the "stop" call itself — resolves the role check against the (deliberately non-admin) impersonation target, permanently locking an impersonating admin out of ever stopping.
- **Service layer** — ownership rules that a role cannot express: self-service edits of a user's own avatar and language (`services/user.py`, `services/user_avatar.py`), the `super_admin` grant/revoke guard, the designated-approver check (`services/approval.py`), the status-change guard (`services/workflow_task.py::_assert_status_change_allowed`, and its mirror in `infrastructure/workflow_task_tools.py::update_workflow_task` for the chat-driven path: changing a task's `status` is restricted to the execution's initiator or an eligible approver of an approval **governing** that task — the task an approval names and every task downstream of it up to the next approval, per `infrastructure/approval_scope.py`; a caller who is only a designated approver may advance a task only within the scope of an approval addressed to them, and a `super_admin` only for a task no approval governs), and the workflow-execution access policy (`services/workflow_execution_access.py`). That policy has two methods: `assert_access` (initiator, a designated approver of the execution, or a super admin — used to authorize driving the execution's agent and creating/updating/deleting its tasks) and `assert_read_access` (the same three plus a plain `admin`, read-only — used to authorize fetching the execution, listing/reading its tasks, and loading its chat history). Deletion is authorized separately, by the route-dependency layer above, not by this policy. The designated-approver check, and the status-change check for a task an approval governs, intentionally exclude `super_admin` (and `admin`) — no exception, not even for a super admin who isn't the addressee. `WorkflowExecutionService.list` and `ApprovalService.list` apply the same initiator-or-designated-approver-or-super-admin-or-admin rule to `GET /workflow-executions` and `GET /approvals`, so nothing appears in a list that `assert_read_access` would then reject on the single-record read. Because `admin`, unlike `super_admin`, can be granted through a group, `assert_read_access` and both `list` methods take the caller's **effective** roles (`caller_roles: EffectiveRolesDep`) as an explicit parameter rather than reading `caller.roles` directly — see "Effective roles" above.

Both raise `ForbiddenError` → HTTP 403 `FORBIDDEN`.

## Development

For conventions on adding new models, repositories, services, and routers, see [.claude/rules/backend-patterns.md](../.claude/rules/backend-patterns.md).

## Running

```bash
cd backend && uv run uvicorn main:app --reload
```

## Testing

```bash
cd backend && uv run pytest
```

Tests run in parallel across CPU cores by default via `pytest-xdist` (`-n auto`, set in `pyproject.toml`'s `addopts`). Worker count is capped at 50% of the host's CPU cores by a `pytest_xdist_auto_num_workers` hook in `tests/conftest.py` (mirroring `frontend/vitest.config.ts`'s `maxWorkers: "50%"`) — this leaves cores free for `frontend` tooling (e.g. `vitest`) running alongside it, since backend and frontend changes are often made together. No LLM API keys are required to run the tests. Pass `-v` for verbose output:

```bash
cd backend && uv run pytest -v
```

`-n auto` is incompatible with `--pdb`/`-s`/`--trace` (pytest-xdist errors out since those need a single process). Disable parallelism for a debugging session with `-n0` (note: `-p no:xdist` alone does *not* work here, since `addopts` still passes `-n auto` and the plugin that understands `-n` would be disabled):

```bash
cd backend && uv run pytest -n0 -k some_test --pdb
```

The suite runs on in-memory SQLite by default. Setting `A2FLOW_TEST_PG_URL`
points every fixture at a real PostgreSQL server instead, which is what a
deployment runs on — worth doing for any change to a query, a model, or a
migration, since the dialects differ on native enum types, sort collation,
`jsonb`, and post-error transaction state:

```bash
docker compose -f ../compose.test.yml up -d
cd backend && A2FLOW_TEST_PG_URL=postgresql+asyncpg://a2flow:a2flow@localhost:5433/a2flow_test uv run pytest
```

`tests/_engine.py` owns that switch: `make_test_engine()` is where every fixture
gets its engine, and it hands back an empty database on whichever backend is
configured. A test that genuinely needs a specific dialect calls
`make_sqlite_engine()` / `make_postgres_engine()` and says why. See
[Testing](../README.md#running-the-backend-suite-against-postgresql) in the root
README for the isolation model and the CI wiring.

## API

All REST endpoints are documented interactively by the [Scalar API reference](http://localhost:3000/api-doc) (frontend route `/api-doc`), generated from the live OpenAPI spec — paths, request/response schemas, status codes, and a built-in "Test Request" console stay in sync with the running backend automatically. This section does not repeat those per-endpoint signatures; it covers only what the spec does not capture: the conventions shared by every endpoint, each resource's business rules, and the two surfaces intentionally **excluded** from the spec — the agent's AG-UI streaming endpoint and the agent's function tools.

### Conventions

- **Base path** — every REST endpoint is served under `/api/v1` (e.g. `GET /api/v1/agent-skills`).
- **Identity** — the caller is resolved from the authenticated `a2flow_session` cookie (see [Authentication](#authentication)); calling a protected endpoint with `curl` needs a logged-in cookie jar saved with `curl -c`/`-b`.
- **CSRF** — state-changing requests (`POST` / `PATCH` / `DELETE`) must echo the `a2flow_csrf` cookie in the `X-CSRF-Token` header.
- **List parameters** — collection endpoints accept shared `limit` / `offset` / sort (`s`) / filter (`q`) query parameters with camelCase field names. The six taggable collections additionally accept a repeatable `tag` parameter carrying tag ids; a record must carry **every** id listed to match (see [Tags](#tags)).
- **Envelope** — JSON responses are wrapped in a uniform `{meta, data, error}` shape by middleware (the `POST /agent` SSE stream and `GET /api/v1/health` are excluded).

### Session management

Sessions are created lazily: the backend ADK session is materialized on the first `POST /agent` request that supplies a fresh `threadId`. The client picks the UUID, and that same UUID is reused on subsequent requests to preserve conversation history. **There is no explicit "create session" endpoint.** The list / get / messages / delete endpoints are in the [API reference](http://localhost:3000/api-doc).

---

### Agent skills

Agent skills are reusable skill definitions that can be attached to workflows. Each record stores a unique `name`, a Git `repoUrl`, an optional `repoPath` (default `""`), and an optional `description`. Deleting a skill that is still referenced by one or more workflows returns `409 CONFLICT_REFERENCED`. CRUD endpoints are in the [API reference](http://localhost:3000/api-doc).

Private repositories are supported through the optional `repoAuthPassword` field — a `NAME/KEY` reference to one entry of a registered [secret](#secrets), whose value is used as the HTTP basic-auth password for the clone — plus `repoAuthUsername` (default `x-access-token`, which suits GitHub PATs). Create/update validates that the **name** half exists and is visible to the caller through access-control tags (`422 FOREIGN_KEY_VIOLATION` otherwise, with a hidden secret reported like a missing one) — on update against the *merged* record, so changing only `repoUrl` re-checks a stored reference — and refuses a password on an `http://` `repoUrl` (`422 INVALID_AGENT_SKILL`); the key is not checked there, since a `vault` secret's keys would need a live Vault read and the two types should behave alike. (`GET /api/v1/secrets/{id}/keys` does perform that read, but it is a picker's lookup — putting it on the save path would make every write depend on Vault being up.) The whole reference is resolved lazily at clone time: a later rename or delete of the secret, or a key that no longer exists, makes the next clone fail with `502 SECRET_RESOLUTION_FAILED`.

The content at `repoUrl`/`repoPath` (e.g. `SKILL.md`) is loaded directly into the workflow agent's LLM prompt, unsandboxed — only register repositories you trust, since their content is effectively an instruction to the agent, not inert data.

Every tenant also has one **built-in** skill (`builtin: true`), named `A2Flow`: a general-purpose skill whose SKILL.md ships with the backend in `builtin_skills/a2flow/` instead of a repository, so a workflow can be generated from a plain prompt without registering a skill first. It lists A2Flow's own tools by name and leaves the procedure to the prompt. The row is inserted by `SqlTenantRepository.create`, `SignupService.complete`, and `seed_builtin_agent_skills` at startup for tenants that predate it, and removed with its tenant. It is born `ready` at a fixed `commitSha`; `SkillManager.skill_dir` resolves it to the bundled directory whatever the sha, so a release's edit to the SKILL.md takes effect on restart. The API refuses to update, pull or delete it (`422 INVALID_AGENT_SKILL`); tags may still be set.

---

### Knowledge bases

A knowledge base (`models/knowledge.py`) is an LLM-maintained wiki in [Open Knowledge Format](https://github.com/GoogleCloudPlatform/open-knowledge-format) v0.2: one row per concept page in `knowledge_pages` (`path` unique within the base, `type`/`title`/`description` as columns, the rest of the frontmatter — `tags`, `sources`, `generated` — in the `meta` JSON column). The bundle's reserved `index.md` files are never stored; `infrastructure/okf.py` derives them whenever pages are read or exported. Sources live in `knowledge_sources`: a `url`, or an uploaded file's bytes in a `LargeBinary` column (same reasoning as session files). Both tables cascade from `knowledge_bases`, and `workflow_knowledge_bases` links workflows to the bases their agents may read.

| Route | Notes |
|---|---|
| `/knowledge-bases` CRUD, `PUT …/{id}/tags` | Writes need `developer`; taggable like the other registries |
| `GET …/{id}/sources` | Every column but the bytes (`KnowledgeSourceRead`) |
| `POST …/{id}/sources/url`, `POST …/{id}/sources/file` | 201 with the source `pending`; schedules the ingest job. Uploads are capped by `KNOWLEDGE_SOURCE_MAX_BYTES` while read and limited to the extensions in `infrastructure/knowledge_extract.py::SUPPORTED_EXTENSIONS` (`422 INVALID_KNOWLEDGE_SOURCE` otherwise) |
| `POST …/{id}/sources/{sid}/reingest` | Resets to `pending` and schedules removal + ingest; refused while `removing` |
| `DELETE …/{id}/sources/{sid}` | Returns the source marked `removing` (not `null`); the job deletes the row once its claims are out of the pages |
| `GET …/{id}/pages`, `GET …/{id}/pages/{path}` | Summaries; one page rendered as its full OKF document |
| `GET …/{id}/export` | Zipped bundle, outside the envelope, served as an attachment |
| `GET`/`PUT /workflows/{id}/knowledge-bases` | The workflow's links. Live, not part of the published snapshot, so writing them never marks a workflow `modified` |

**Ingest** (`services/knowledge_ingest.py::run_knowledge_job`, handed to `BackgroundTasks` and injected as `KnowledgeJobDep`) converts the source to Markdown with MarkItDown (`infrastructure/knowledge_extract.py`; URLs are fetched with every hop — redirects followed by hand — re-checked by `assert_public_http_url`). The conversion runs in a child process (`python -m infrastructure.knowledge_extract`; each tenant may run `system_settings.knowledge_conversions_per_tenant` of them at once per server process, see below), because an untrusted Word file or PDF can inflate far past its upload size: the child may allocate 1 GiB beyond what the loaded converter holds (`RLIMIT_DATA`, Linux only), is killed after 10 minutes, and fails a conversion whose Markdown is longer than `KNOWLEDGE_SOURCE_MAX_BYTES` characters. The job then runs a throwaway ADK `LlmAgent` on `InMemoryRunner` with four tools over an in-memory working copy of the base's pages (`WikiEditor`: `list_pages`, `read_page`, `write_page`, `delete_page`). The agent merges the source into existing topic pages, citing each claim with a keyed footnote whose label is the source's `citationKey`. The source text is untrusted (anyone who can edit a registered page writes it), so it reaches the agent between tags named with a random token, and provenance is the editor's, never the model's: `write_page` takes no source list but derives the page's `sources` from what it already lists plus the job's source, refusing a footnote that cites any other key; `delete_page` removes only a page citing nothing but the job's source; and a removal pass may write or delete only the pages citing the source when it began (`WikiEditor.removal_scope`). Everything a source changed therefore carries its key, and removing the source reaches all of it. Only when it is done are the edits written back, in the same transaction as the source's `ready` status — so a failed job leaves no partial pages, and no write lock is held while the model runs. A long source is read in `KNOWLEDGE_INGEST_CHUNK_CHARS` parts, each on a fresh session. Jobs on one base serialize on `infrastructure/locks.py::knowledge_base_key` (waiting, unlike skill sync, since each job's work is distinct).

**Removal** shows the agent only the pages whose `sources` cite the key, then drops any leftover entry in code and deletes pages left with no sources. Re-ingest is removal followed by ingest in one job.

**Retrieval** is navigational, not embedding-based: the design agents (the unattended initial design run as well as the design chat) and the execution agent get `list_knowledge_bases`, `read_knowledge_index`, `read_knowledge_page`, and `search_knowledge` (`infrastructure/knowledge_tools.py`), which resolve the workflow from the ADK session at call time and see only its linked bases. `POST /agent-skills/{id}/workflows` takes optional `knowledgeBaseIds` and links them before scheduling the initial design run. Search is a case-insensitive substring match ranked by where terms hit (title > description > body); move it to PostgreSQL full-text search if bases grow large. The tools honour access-control tags: a linked base is hidden (reported as not linked) unless the acting user's groups hold its gates — the user chatting in a design session, the run's initiator in a run (`access_tag_ids_for_user`; admins are unrestricted).

---

### Tags

A tag is a tenant-scoped label — a `name` unique within the tenant plus a `color` naming one of eight fixed palette slots — that secrets, workflows, MCP servers, agent skills, knowledge bases, tool mocks, and user groups are classified by. One vocabulary serves all seven. CRUD endpoints are in the [API reference](http://localhost:3000/api-doc); writes require `admin` **or** `developer`, since secrets are administered by the former and the other resources by the latter — except that creating, editing, or deleting a tag that is (or would become) an access-control gate is `admin`-only (`services/tag.py::TagService`; a `developer` gets `403 FORBIDDEN` on the whole write, not just on a change to the flag). A plain tag's create/edit/delete stays open to `developer`.

Attachment lives in one join table per resource type (`secret_tags`, `workflow_tags`, `mcp_server_tags`, `agent_skill_tags`, `mcp_tool_mock_tags`, `user_group_tags`, `knowledge_base_tags`), each keyed by the record's id and the tag's **id** — never its name, which is what makes a rename free of any re-sync. Separate tables rather than one polymorphic table because a polymorphic owner column cannot carry a real foreign key; with real ones, `ondelete="CASCADE"` on both sides cleans up an attachment when either the record or the tag is deleted. Deleting a tag therefore detaches it everywhere instead of being refused.

A tag with `accessControl: true` also **gates** the records it labels. A caller may list, read, edit, delete, execute, or otherwise act on such a record only when the tags attached to the caller's user groups, taken together, include every access-control tag the record carries; otherwise the record is missing from list responses and reads as `404 NOT_FOUND` by id, so its existence is never confirmed. A `super_admin` is exempt (platform-scoped, so never a group member). Unflagged tags remain plain filters. A workflow execution snapshots its workflow's tags when it starts and its approvals carry no tags of their own, so the same rule reaches a run through the copied tags: driving its agent, reading its tasks, or deciding an approval under it all read as `404 NOT_FOUND` for a caller whose groups have since lost such a tag, even the run's initiator or the approval's designated approver. Two things stay outside the rule on purpose: resolving a `${secret:NAME/KEY}` placeholder or a run's agent skill *on behalf of* a workflow or MCP server (a requester need not hold the secret's tag for the workflow to run), and foreign-key existence checks. Binding an MCP tool to a task template is gated like opening the server: `POST`/`PATCH /api/v1/workflow-task-templates` reject, with `422 FOREIGN_KEY_VIOLATION` (as for a missing server), a new binding to a server the caller cannot see; a server the template already binds stays writable, and discarding unpublished changes restores the published bindings regardless. The check lives in the task-template repository, so the workflow **design agent** — the exception to "tools act for the system", since it acts for the user chatting with it — goes through it too: `register_task_templates` / `create_task_template` / `update_task_template` refuse the same servers, and `list_mcp_tools` omits them. A run's own listing and `call_mcp_tool` are not narrowed by tags. `PUT …/tags` refuses, with `403 FORBIDDEN`, an access-control tag the caller's groups do not carry — attaching it would hide the record from the caller on their next request — except on a user group, since tagging a group is how an admin grants access. The enforcement lives in the repository layer next to tenant scoping; see "Access-control tags in the Repository Layer" in [.claude/rules/backend-patterns.md](../.claude/rules/backend-patterns.md).

Tags are **not** a field of a resource's create/update payload: those table classes inherit their `...Create` schema, so a `list[str]` added there would have to become a column of the resource's own table. Attachment is written through `PUT /api/v1/{resource}/{id}/tags` (body `{"tagIds": [...]}`, replacing the set wholesale, capped at 50) and read back as `tagIds` on each resource's `...Read` projection. The sub-resource is gated by the *record's* write role, not the tag's — so a `developer` may tag an MCP server or a `local` secret, but not a `vault` secret (see Secrets below). A tag id belonging to another tenant is reported as `422 FOREIGN_KEY_VIOLATION`, never as "exists elsewhere".

Filtering is a separate axis from `q`: `?tag=<id>` is repeatable and conjunctive, applied as one correlated `EXISTS` per tag before the page window. `q=tagIds:…` and `s=tagIds` are rejected as unknown fields — `apply_filters`/`apply_sort` resolve names against the model, and keeping tags out of that grammar is what lets the `readable=` guard stay strict.

---

### MCP servers

A registry of [MCP](https://modelcontextprotocol.io/) servers whose tools the workflow agent can bind to WorkflowTasks. Each record is discriminated by `transport`:

| `transport` | Fields | Connection |
|---|---|---|
| `streamable_http` (default) | `url`, `headers` | One streamable HTTP session per operation, 30-second timeout (paused while a person answers the server's [elicitation](#mcp-elicitation)). SSE-transport servers are not supported. |
| `stdio` | `command`, `args`, `env` | One child process per operation, 120-second timeout — the larger budget covers a cold `npx -y pkg@version` / `uvx pkg` download. `command` is restricted to `npx`/`uvx`, the only two runtimes the image that launches it ships. |
| `script` | `language`, `source`, `packages`, `env` | Launched like `stdio` (same process model and timeout), through a runner bundled in `infrastructure/script_runners/`. See below. |
| `builtin` | — | A2Flow's own tools (`infrastructure/builtin_mcp.py`, today `send_email`), answered in the backend process by the [MCP gateway](#mcp-gateway) and `MCPServerService.list_tools`; never handed to the executor or the proxy, since they need the database. One row per tenant, named `A2Flow`, inserted by `SqlTenantRepository.create`, `SignupService.complete`, and `seed_builtin_mcp_servers` at startup for tenants that predate it, and removed with its tenant. The API refuses to create one (`MCPServerCreate` rejects the transport) and to update or delete one (`422 INVALID_MCP_SERVER`); tags may still be set. `send_email` stages one `outbound_emails` row per recipient (`notification_id` null, created by the system user) and fails as a tool error while `resolve_smtp()` returns nothing. |

Literal `headers` / `env` values are stored in plaintext; to keep a credential out of the record, embed a `${secret:NAME/KEY}` placeholder referencing a registered [secret](#secrets) — placeholders are expanded only when connecting, and a reference that no longer resolves fails the connection attempt (`502 SECRET_RESOLUTION_FAILED` on the REST path; a per-server `error` entry on the agent path, where the expansion is done by the [MCP gateway](#mcp-gateway)).

A `${gcp-token:NAME/KEY}` placeholder works in the same places and fails the same way, but instead of the entry's value it expands to a Google OAuth 2.0 **access token** minted from it (`infrastructure/google_token.py`). The entry must hold a Google credential JSON: a service account key (tokens are minted with the `cloud-platform` scope), or the `authorized_user` JSON `gcloud auth application-default login --client-id-file=… --scopes=…` writes, whose refresh token carries the scopes consent granted. This is how a Google Cloud remote MCP server such as GKE's (`https://container.googleapis.com/mcp`) is authenticated — they reject API keys and do not support Dynamic Client Registration, so the MCP SDK's own `OAuthClientProvider` is not used. The parsed credential is cached per process on the JSON text and google-auth refreshes its token when it expires, so the token endpoint sees roughly one call an hour per credential, not one per tool call; the expansion runs before the `${secret:…}` pass, and the minted token crosses to the [MCP proxy](#mcp-proxy) as an already-resolved header value.

A stdio server runs its `command` in the [MCP proxy](#mcp-proxy) container — a local `uvicorn main:app` runs it in the backend process instead, since it has no proxy configured. `args` is handed to the process as a list and never through a shell, and the child inherits only the variables `mcp.client.stdio.get_default_environment()` deems safe (`PATH`, `HOME`, …) merged with the configured `env`. Writes are gated behind the same `developer` role as any other MCP server write.

An `args` entry may also embed `${env:NAME}`, referencing a key of that same server's own `env` — useful for a launcher that expects a value as a CLI flag rather than reading it from the process environment. `NAME` must be a key of `env`; the reference is checked eagerly against the *merged* result on both create (`MCPServerCreate`'s validator) and update (`MCPServerService.update`, `422 INVALID_MCP_SERVER`) — including a PATCH that removes the `env` key an existing `args` entry still names. Expansion itself happens in `resolve_connection` after `env`'s own `${secret:NAME/KEY}` placeholders resolve, so `${env:NAME}` transparently picks up a secret-backed value; `StdioConnection.label` (used in `MCP_UNREACHABLE` error details and logs) is built from the *unexpanded* `args`, so an expanded value never leaks there.

A script server is resolved by `resolve_connection` into a `StdioConnection` that starts the runner for its `language` with `source` in the `A2FLOW_SCRIPT_SOURCE` environment variable, beside the resolved `env`. Python runs `python_runner.py` on `sys.executable` in isolated mode without `site` (`-I -S`), so none of the interpreter's site-packages -- the backend's own dependencies included -- is importable: a script sees the standard library plus its declared packages. The runner is therefore a standard-library-only JSON-RPC loop too: it `exec`s the source into a fresh module and serves every public top-level function defined there (not imported), with descriptions from docstrings and input schemas from type hints (`str`, `int`, `float`, `bool`, `list[X]`, `dict`, `Literal[...]`, unions such as `X | None`; anything else accepts any value, and arguments are passed through uncoerced). JavaScript runs `node_runner.mjs`, a dependency-free JSON-RPC loop that imports the source as a `data:` URL ES module and serves its public exported functions, using each one's `description` / `inputSchema` properties. A script's `packages` (up to 20 pip requirements or npm specs, each starting with a letter, digit, or `@` so no installer reads one as a flag) reach the runner as a JSON array in `A2FLOW_SCRIPT_PACKAGES`. Each runner installs them before loading the source, into `~/.cache/a2flow-script-packages/<language>/<sha256>` keyed by the sorted set plus the Python version or Node ABI: Python with `uv pip install --target`, prepended to `sys.path`; JavaScript with the `npm` bundled beside `node`, after which the source is written into that directory and imported from a file, since a `data:` URL cannot resolve a bare specifier. A directory is built under a temporary name and renamed into place, so concurrent launches never see a partial install. An install failure is a load failure like any other, so the installer's stderr reaches the Test Run panel instead of a closed connection. Both runners point the script's `print()` / `console.log()` at stderr, since stdout carries the protocol. Both images carry the runners at the same path, and the connection spec the backend signs names the interpreter and runner explicitly, so the proxy needs nothing script-specific; only the `mcp-proxy` image has Node.js, so a local backend needs `node` on `PATH` to run JavaScript scripts. `source` is capped at 30,000 characters (the env-var transport; Windows limits one variable to 32,767), and Python source must `compile()` on create and on the merged PATCH result (`422`); JavaScript is not checked, since the backend image has no Node.js.

The CRUD endpoints are in the [API reference](http://localhost:3000/api-doc). On create, `name` is always required, plus `url` for `streamable_http`, `command` for `stdio`, or `language` and `source` for `script`; mixing shapes fails Pydantic validation (`422 VALIDATION_ERROR`) and a duplicate name returns `409 CONFLICT_UNIQUE`. On update, sending `headers` / `args` / `env` replaces the whole collection while omitting it leaves it unchanged, and the *merged* per-transport shape is validated by `MCPServerService.update` (`422 INVALID_MCP_SERVER`) — switching transport clears the other shape's fields automatically. Two more behaviors are worth calling out: `GET /api/v1/mcp-servers/{id}/tools` connects to the server live and returns its advertised tools (`name`, `description`, `inputSchema`), or `502 MCP_UNREACHABLE` if it cannot be reached or launched within its timeout; and a server cannot be deleted while WorkflowTask tool bindings still reference it (`409 CONFLICT_REFERENCED`). `POST /api/v1/mcp-servers/python-lint` (developer role) backs the admin form's source editor: it takes `{source, packages}` and returns `ScriptDiagnostic`s (1-based lines, 0-based character columns) — a syntax error alone, or else warnings for runner-convention slips (no public top-level function, a parameter without a type hint, a function without a docstring, a non-stdlib import — skipped once any package is declared, since a distribution's name need not match its module). JavaScript is linted in the browser with acorn, since the backend image has no Node.js. `POST /api/v1/mcp-servers/script-tools` and `POST /api/v1/mcp-servers/script-call` (developer role) back the form's **Test Run** panel: both take an unsaved `{language, source, packages, env}` (plus `toolName` and `arguments` for a call), resolve its `env` placeholders, and launch the runner through the configured MCP executor. A load or launch failure is returned in the body with `200` — `ScriptToolsResult.error`, or `ScriptCallResult.isError` with the reason in `content` — rather than as `502 MCP_UNREACHABLE`, since the reason quotes only the caller's own script. Through the proxy a test call goes to `/test-call-tool`, which needs no tool certificate but accepts only a stdio spec whose last argument is a script runner. The runners themselves complete the MCP handshake even when the script fails to load, answering `tools/list` with a JSON-RPC error and `tools/call` with an `isError` result that carry the traceback.

`GET /api/v1/mcp-registry` proxies the official [MCP registry](https://registry.modelcontextprotocol.io/) for server discovery. It accepts `search` (substring matched against server names) and `cursor` (pagination) query params and returns `{ servers, nextCursor }`, where each server is flattened to the fields A2Flow can use. A server is surfaced through its streamable-HTTP remote when it has one, otherwise through its first stdio package published to npm or PyPI — flattened to a best-effort `command`/`args`/`env` (`runtimeHint` or `npx`/`uvx`, then the rendered runtime arguments, the `identifier@version` reference, and the rendered package arguments). OCI/NuGet packages and SSE-only remotes are skipped, since nothing in the image can launch them, as is any package whose `runtimeHint` names a command other than `npx`/`uvx`, since the backend only accepts those two. The registry base URL is configurable via the `MCP_REGISTRY_URL` env var (default `https://registry.modelcontextprotocol.io`); a registry that cannot be reached returns `502 REGISTRY_UNREACHABLE`. Registration itself reuses the ordinary `POST /api/v1/mcp-servers` create flow from a pre-filled admin form.

---

### User groups

Tenant-scoped bundles of users (`user_groups`) that grant their `roles` to every member; membership lives in the `user_group_members` join table. Writes require `admin`; reads are open like every other collection.

`roles` is a JSON list with the same shape as `users.roles`, minus `super_admin`: a field validator rejects it (`422 VALIDATION_ERROR`, and the constraint lands in `openapi.yaml` so the generated frontend Zod schema rejects it client-side too) and the `ck_user_groups_no_super_admin` check constraint backs that up. Members must be usable users of the group's own tenant — a user of another tenant, a soft-deleted one, or the seeded system user is rejected as `422 FOREIGN_KEY_VIOLATION`, reported as a missing reference so membership never confirms an id exists elsewhere. Since a `super_admin` is platform-scoped (`tenant_id IS NULL`), that same check is what keeps `super_admin` un-grantable through inheritance.

`memberIds` is carried on the create/update/read models but is **not** a column, so it can be read yet never filtered or sorted on (`400 INVALID_QUERY`). Supplying it replaces membership wholesale; omitting it on a `PATCH` leaves it untouched. Names are unique per tenant (`409 CONFLICT_UNIQUE`). Deleting a group cascades its membership rows away; the user side of that join is `ON DELETE CASCADE` too, so a grouped user stays hard-deletable rather than being forced down `SqlUserRepository.delete`'s soft-delete fallback.

`PUT /api/v1/users/{user_id}/groups` is the same membership seen from the user's side, so an admin can manage it from either page. It replaces the user's group set wholesale (hence `PUT`), and returns the updated `UserRead` whose `groupRoles` already reflects the change. CRUD endpoints are in the [API reference](http://localhost:3000/api-doc).

---

### Secrets

Named bundles of key/value entries — the shape a Vault KV path has — consumed by MCP server placeholders and agent-skill repository clones. Each secret is either `local` — the submitted `entries` map is stored in the `secrets` table as `{key: Fernet ciphertext}`, encrypted with the owning tenant's data key (see **Encryption keys** below), with entry keys kept in plaintext so they can be listed without decrypting — or `vault` — only a KV v2 reference (`vaultMount`, `vaultPath`) is stored and every key at that path is read at resolution time from the HashiCorp Vault the **secret's own tenant** reads from. A tenant's own Vault connection — address, `token` or `approle` auth, and a write-only credential stored as Fernet ciphertext and reported only as `vaultCredentialSet` — lives on the tenant record and is edited by the tenant's `admin` through `PATCH /api/v1/admin-settings` (`422 INVALID_TENANT` for an address without a usable credential; the address is an SSRF-checked `HttpUrl`, and the client also refuses a non-public peer at connect time). A tenant without one falls back to the **global Vault**, whose address alone is in system settings (`vaultAddr` on `PATCH /api/v1/system-settings`, `super_admin` only; private addresses allowed). There is no shared credential: each tenant logs in with its own (`globalVaultAuthMethod`, `globalVaultRoleId`, `globalVaultApproleMount`, write-only `globalVaultCredential` reported as `globalVaultCredentialSet`), set by a `super_admin` on `PATCH /api/v1/tenants/{id}` and checked by the same rules (`422 INVALID_TENANT`). Isolation on the global Vault is therefore Vault's job, not A2Flow's: a secret reads the `vaultMount`/`vaultPath` it names, and the policies attached to the tenant's credential decide whether that is allowed. Because a `vault` secret is read with the tenant's own credential, choosing its path is reading it: every write to one — creating it, any `PATCH` (switching a `local` secret to `vault` included), `PUT …/tags`, `DELETE` — is `admin`-only (`services/secret.py::SecretService`, `403 FORBIDDEN`), while `local` secrets stay writable by `developer`. Otherwise a developer could point a secret of their own at the path behind one an access-control tag hides from them. `infrastructure/vault_client.py::TenantVaults` keeps one client per connection (a tenant's own, and `global:<tenant id>` for its global login) and rebuilds it when the stored settings change, so an AppRole token is reused across requests.

**Encryption keys.** `infrastructure/secret_cipher.py` resolves the deployment's master Fernet key (`SECRET_ENCRYPTION_KEY`, else the key file, else generated; see [Secret management](../website/docs/operations/configuration.md#secret-management)). The master encrypts only platform-owned values (`system_settings.smtp_password` / `llm_api_key`, the MCP CA key, the OIDC and SAML state cookies) and each tenant's `tenants.data_key`: a random Fernet key the `Tenant` model generates on construction (`new_data_key`). Everything a tenant owns is encrypted with that data key: its local secret values, `vault_credential` / `global_vault_credential` / `oidc_client_secret` / `llm_api_key`, and `mcp_tool_certificates.private_key_encrypted`. Callers holding the tenant row use `data_key_cipher(tenant.data_key)`; callers holding only an id use `infrastructure/tenant_cipher.py::TenantCiphers.for_tenant`. A ciphertext moved to another tenant's row therefore does not decrypt. `TenantService.create` makes the data key before the insert, since the payload's credentials are encrypted with it first.

**Rotating the master key.** `SECRET_ENCRYPTION_KEY_FALLBACKS` lists previous master keys; `get_secret_cipher()` then wraps a `MultiFernet` that encrypts with the current key and decrypts with any of them. `infrastructure/bootstrap.py::rotate_master_key` runs first in `main.py::_bootstrap` (after the migrations, under the startup lock) and, while fallbacks are set, rewrites every master-key ciphertext not yet under the current key: `tenants.data_key`, `system_settings.smtp_password` / `llm_api_key`, and the MCP CA's `private_key_encrypted` (`SecretCipher.rotate` returns `None` for a value already current, so later restarts write nothing). Tenant data keys are re-wrapped, never replaced, so nothing a tenant owns is touched. The SSO state cookies are not stored and simply decrypt through the fallbacks for its ten minutes. Anything new encrypted with the master key must be added to `rotate_master_key`.

References always name one entry, as `NAME/KEY` (`${secret:NAME/KEY}` in a placeholder). The key is required even for a single-entry secret; a key-less reference raises `502 SECRET_RESOLUTION_FAILED` rather than passing through unsubstituted.

`GET /api/v1/secrets/{id}/keys` lists one secret's entry keys for both types alike — from the stored map for a `local` secret, from a live KV v2 read for a `vault` one (`502 SECRET_RESOLUTION_FAILED` when the tenant has neither its own Vault nor a global one, or it is unreachable). It exists because the read view's `keys` field is necessarily empty for a `vault` secret, and doing that live read for every row of a list response would be far too expensive; the agent-skill auth-password picker calls it for whichever secret is selected. Only key names cross the wire.

The API is **write-only for values**: create/update accept plaintext `entries`, but every response uses a read view exposing only the sorted entry `keys`, so neither a plaintext nor a ciphertext value is ever serialized to clients. On update, omitting `entries` keeps the stored map; supplying it replaces the map wholesale (keys left out are deleted), with an **empty-string value meaning "keep the ciphertext already stored under this key"** — the only way a client can preserve a value it never receives. An empty value for a key that does not exist yet, or a map that would leave the secret with no entries, returns `422 INVALID_SECRET`; so does switching `type` into an invalid merged shape (e.g. a `vault` secret with `entries`), while a valid switch clears the other shape's fields. Names are unique (`409 CONFLICT_UNIQUE`) and entry keys and names both use the slug charset (letters, digits, `.`, `_`, `-`) — the absence of `/` is what keeps `NAME/KEY` unambiguous. Deletion is never blocked by references; dangling ones fail at their next resolution with `502 SECRET_RESOLUTION_FAILED` (the failure reason is logged server-side only). CRUD endpoints are in the [API reference](http://localhost:3000/api-doc).

---

### Workflows

A workflow pairs an agent skill with a **pre-designed task list** (its task templates). Each workflow references exactly one agent skill; a single agent skill may be used by multiple workflows. There is no bare `POST /workflows`: a workflow is born from `POST /api/v1/agent-skills/{skill_id}/workflows` ("Generate workflow", body `{name, prompt}`, developer-gated), which registers the row in `status: "generating"` together with its [design session](#design-sessions), then runs the prompt through an unattended design agent in a background job (`services/workflow_design.py`). Success summarizes the conversation into `generated_prompt` (one LLM call via `infrastructure/summarizer.py`, falling back to the transcript head), writes a short requester-facing `description` with a second call (`describe_design_transcript`; left empty on failure — never the transcript, which requesters must not see — and never over a description typed while the design was generating), sets `status: "draft"`, and raises a `workflow_draft_ready` notification; any failure lands as `status: "failed"` plus `generationError` and raises a `workflow_generation_failed` notification. Note that `ADKAgent` reports an LLM failure as a `RunErrorEvent` in the event stream rather than raising, so the job inspects the events it drains — a run that errors is failed even if it registered templates first, and its `RunErrorEvent` code (e.g. `EXECUTION_TIMEOUT`) names the failure class in `generationError`. Recorded reasons are fixed summaries; the raw provider/exception text is logged server-side only. `status` and `generationError` are server-managed and cannot be written through `PATCH` (which edits `name`, `description`, `prompt`, and — for a super admin only — `generated_prompt`).

A workflow carries two kinds of text. **`prompt`** (a developer's override) and **`generatedPrompt`** (the AI summary it falls back to) are what a run is told: the effective one is copied into `WorkflowExecution.prompt` and handed to every turn of the run as `Workflow prompt` context. **`description`** is plain prose for people — no run ever reads it. Prompts are shown only to an `admin`, `developer`, or `reviewer` (or `super_admin`): for anyone else `services.workflow.prompt_hidden_from` blanks `prompt`/`generatedPrompt` on the workflow, its version history, and its runs, and the list queries treat those columns as `NULL` so a `q=prompt:like:…` filter cannot read them back.

`POST /api/v1/workflows/{id}/generate-prompt` (developer-gated) re-runs that summarization on demand, which is the only way `generated_prompt` is refreshed after generation. It reads the workflow's design conversation out of the ADK session store, summarizes it, saves the result, and returns the updated workflow; a `published` workflow becomes `modified`, since a run whose `prompt` is empty falls back to the summary. A workflow still `generating`, or one with no design conversation to summarize, returns `409 WORKFLOW_PROMPT_NOT_GENERATABLE`; a failing LLM call returns `502 SUMMARIZATION_FAILED` (the raw reason is logged server-side only).

`POST /api/v1/workflows/{id}/publish` (reviewer-gated) makes a workflow executable: it requires at least one task template and no generation in flight (`409 WORKFLOW_NOT_RUNNABLE` otherwise) and **freezes the design** into the workflow's `WorkflowPublishedVersion` row (name, description, effective prompt, and every task template with its edges and tool bindings), and sets `status: "published"`. Executing a workflow — `POST /api/v1/workflows/{id}/execute`, requester-gated — accepts published, `modified`, and (developer-only) draft workflows (`409 WORKFLOW_NOT_RUNNABLE` otherwise), snapshots its configuration into a new `WorkflowExecution`, and copies its templates into the execution's tasks (see below). The remaining endpoints (list/get/patch/delete, `GET /{id}/task-templates`) are in the [API reference](http://localhost:3000/api-doc); `GET /{id}/messages` and `POST /{id}/agent` serve the workflow's [design session](#design-sessions).

Editing a published workflow does not silently change what runs. A `PATCH /workflows/{id}`, a prompt regeneration, or any task-template write moves a `published` workflow to **`status: "modified"`** — the first two through `WorkflowRepository.mark_modified` (called from `WorkflowService.update` and `WorkflowDesignService.generate_prompt`), template writes through its counterpart `mark_design_edited` (called from `WorkflowTaskTemplateService`). A `modified` workflow is still runnable, but `execute` resolves its task templates from the published snapshot instead of the live rows — name, prompt, and tasks all come from the version captured at publish time. Publishing again promotes the edits (and re-freezes the snapshot); `POST /api/v1/workflows/{id}/discard-changes` (developer-gated) does the opposite, rewriting the task templates from the snapshot — reusing the original template IDs, so the recorded edges stay valid — restoring the recorded name, description, and prompt, and returning
 the workflow to `published`. Discarding anything but a `modified` workflow returns `409 WORKFLOW_NOT_MODIFIED`; a snapshot binding an MCP tool whose server has since been deleted fails the restore with `422 FOREIGN_KEY_VIOLATION`.

Every publish adds a snapshot rather than replacing one: `workflow_published_versions` holds one row per publish, numbered by `version` (unique per workflow), and the row with the highest number is the current published design. Every read that means "the published snapshot" — `execute`, the published view served to non-developers (including the SQL half in `SqlWorkflowRepository.list`), and `discard-changes` — narrows to that row through `latest_version_clause` (`models/workflow_published_version.py`). `GET /api/v1/workflows/{id}/versions` lists the history (newest first, standard list query params, `templates` omitted and not queryable), open to anyone who may read the workflow. `POST /api/v1/workflows/{id}/versions/{version}/restore` (developer-gated) writes a version back into the live design the same way `discard-changes` does, but never publishes it: a `published`/`modified` workflow becomes `modified` (or `published` when the latest version is restored), `draft`/`failed` stay put, `generating` is refused with `409 WORKFLOW_NOT_RUNNABLE`, and an unknown version is `404`. A run records the version it copied its design from in `WorkflowExecution.workflow_version` (`null` for a draft run).

`Workflow.internal_notes` sits outside the design: free-text notes (why a version was restored, say) that no run reads and no snapshot copies, so publishing, restoring, and `discard-changes` all leave them alone. They are written only through `PUT /api/v1/workflows/{id}/internal-notes` (`{"internalNotes": "..."}`; empty or `null` clears), gated to `admin`/`developer`/`reviewer`, which never marks the workflow `modified`; `WorkflowUpdate` deliberately omits the field, so `PATCH` ignores it. Reads follow `prompt_hidden_from` like the prompt: anyone else gets `internalNotes: null` and filters/sorts on it as `NULL`.

The design agent's tools trigger the same transition. They go straight to the repository (`infrastructure/task_template_tools.py`) rather than through `WorkflowTaskTemplateService`, so each write tool calls `mark_design_edited` itself — task templates refined by chat have drifted from the published snapshot just as much as ones edited through the REST API. During the initial background generation run the workflow is still `generating`, which the call leaves alone, so nothing special is needed there.

The two methods differ in one respect: **`mark_design_edited` also recovers a `failed` workflow to `draft`**, clearing its `generationError`. `failed` is not terminal — the design chat is where a user repairs a design run that failed, and rebuilding the task templates is what repairs it, so the recorded reason would otherwise keep describing a design that no longer exists (the generation job runs once, at creation, and there is no endpoint to re-run it). `mark_modified` deliberately does not: renaming a workflow or re-summarizing its description repairs nothing.

---

### Workflow task templates

A workflow task template is one step of a workflow's pre-designed task list, owned by the workflow (`workflow_id` FK, `ON DELETE CASCADE`). Templates mirror [workflow tasks](#workflow-tasks) structurally — `title`, optional `description`, DAG edges (`workflow_task_template_dependencies`, cycle-checked exactly like task edges), and MCP tool bindings (`workflow_task_template_tool_bindings`, server side `ON DELETE RESTRICT`) — but carry **no status**: the lifecycle belongs to a run. They are written by the design agent's tools (`infrastructure/task_template_tools.py`) and by the developer-gated manual CRUD endpoints (`POST /workflow-task-templates`, `GET`/`PATCH`/`DELETE /workflow-task-templates/{id}`, listing on `GET /workflows/{id}/task-templates`), all in the [API reference](http://localhost:3000/api-doc). At execute time the templates are copied into the new session as `pending` WorkflowTasks in dependency order, ids remapped, bindings included — so template edits never affect runs already started. Editing a template — through the CRUD endpoints or through the design agent's tools — also moves a `published` parent workflow to `modified`, after which runs use the published snapshot rather than these rows until the workflow is published again (see [Workflows](#workflows)).

---

### Design sessions

A **design session** is the chat in which a workflow's task templates are produced and refined — the design-time counterpart of a workflow session. Like a workflow session it has no record of its own: it is the ADK session named by `Workflow.session_id`, minted by the generation flow and pinned to the skill revision published at that moment (`Workflow.agentSkillCommitSha`), so the workflow's id addresses it. The workflow's `createdBy` keys the ADK session, so everyone entering the chat shares one history rather than forking a private session. The background generation run posts the prompt as its first message, so opening the chat later shows the full conversation. Like a workflow session, a design session is **shared**: every `developer` in the tenant may read and drive it, every `reviewer` may also read it, and the workflow's creator may always read and drive it even if their role is later revoked (super admins bypass both checks — see `WorkflowService._assert_design_access`). Sharing follows from the role rather than from a per-record participant list, so unlike `WorkflowExecution` it needs no access-policy object. Because several people post into one ADK session, each message is attributed to its real sender the same way a workflow session's is: `POST /workflows/{id}/agent` snapshots the chat's attributable events inside the run lock, records the caller as the sender of any that appear afterwards (on the cancellation path too, shielded, so an abandoned run's messages aren't left ownerless), and `GET /workflows/{id}/messages` returns each message's `senderUserId`. The rows land in `message_meta` under `workflow_id`; the read/diff/merge logic itself lives in `services/session_attribution.py`, shared with `WorkflowExecutionService`. Messages the unattended generation run produced carry no sender, so the UI falls back to `createdBy`. There is no task association here — a design session edits task *templates* rather than working through status-ful tasks — so `workflowTaskId` is always null.

Endpoints: `GET /workflows/{id}/messages` (empty until the generation run starts) and the streaming `POST /workflows/{id}/agent` (excluded from the spec like the other agent endpoints) — the same `/messages` + `/agent` sub-resource pair `workflow-executions` uses for its workflow session. The agent resolved for this chat runs with the interactive **design** instruction and toolset — it edits the workflow's templates and never executes anything. The session goes away with its workflow row, and the skill-store prune keeps every revision a workflow's design session still pins.

---

### Workflow executions

A `WorkflowExecution` is the snapshot record created when a published workflow is executed via `POST /workflows/{id}/execute`, pre-filled with `pending` WorkflowTasks copied from the workflow's templates. Its **workflow session** — the chat the run happens in — is run entirely by the server (`services/session_runner.py`): the kickoff is queued when the run is created, an approval decision queues the turn that resumes it, and a person's message or form answer is queued with `POST /workflow-executions/{id}/sessions/{sid}/input`. A run may be worked in several ADK sessions (`GET /workflow-executions/{id}/sessions`); each serves its history at `GET .../sessions/{sid}/messages` (with the `streamCursor` to continue from, and `running` plus the turn's own message while a turn is queued or under way, since the history only gains that message when the turn ends) and its live events at `GET .../sessions/{sid}/stream?after=<cursor>`, an SSE stream every viewer can follow, whichever replica runs the turn. When the task graph branches, `services/execution_branching.py` forks a branch session (`infrastructure/session_fork.py` copies the parent's ADK events up to the last point with no open function call, recording the count in `fork_event_count` so the branch's history starts after it) for a task whose session is busy, up to `EXECUTION_MAX_PARALLEL_SESSIONS`; `services/session_settle.py` marks a branch with no unfinished tasks `done` with its last reply as `summary`, and the main session reads those summaries as context before working a join. A session paused on an approval takes no chat message (409 `SESSION_AWAITING_APPROVAL`); `POST .../sessions/{sid}/consultation` instead forks a **consultation** from it (`ExecutionSession.kind = consultation`; the partial unique index `uq_execution_sessions_open_consultation` keeps it to one open per session, so a racing first question reuses the winner), whose turns get a consultation context instead of the branch one and no `render_approval` client tool. A consultation is never assigned a task, never counts toward `EXECUTION_MAX_PARALLEL_SESSIONS` or the run's scheduled/running status, is left out of the branch summaries, and is refused by `update_workflow_task`, `wait_until`, and `write_session_file`; MCP calls and `request_approval` are already refused since it owns no task. `ApprovalService` closes it (`done`) when it queues the decision, and `settle_turn` closes one whose parent stopped waiting while its turn ran. The execution metadata is fetched via `GET /workflow-executions/{id}`, and the list endpoint (ordered most recent first) is scoped to the caller: a super admin sees every execution in the tenant, everyone else sees only executions they initiated or are a designated approver of. The runner builds each turn's AG-UI `context` server-side — the workflow's summarized `description`, the session's file list, and the A2UI entries from `infrastructure/client_contract.json` — so the execution agent receives the design intent as trusted context, and nothing a client sends can add to it.

The list (ordered most-recent-first) and get endpoints are in the [API reference](http://localhost:3000/api-doc).

---

### Session files

A workflow session also holds files (`models/session_file.py`, table `session_files`), addressed by the execution the same way its chat is:

| Route | Who | Notes |
|---|---|---|
| `POST /workflow-executions/{id}/files` | `assert_access` — initiator, designated approver, super admin | Multipart (`file`), returns `ApiResponse[SessionFileRead]` (201). A plain `admin` is refused: putting a file in front of the agent is acting on the run |
| `GET /workflow-executions/{id}/files/{file_id}/content` | `assert_read_access` — the above plus a plain `admin` | Raw bytes, deliberately outside the envelope like `GET /users/{id}/avatar` |

Bytes live in a `LargeBinary` column, not on disk: the row's `workflow_execution_id` is `ON DELETE CASCADE`, so a file lives exactly as long as its run, and no shared volume or cleanup job is needed. `SessionFileRead` mirrors every column **except** `data`, which is what keeps a response from ever carrying file bytes; `SqlSessionFileRepository.list_for_execution` defers the column for the same reason.

Downloads are always served as `application/octet-stream` with `Content-Disposition: attachment` (RFC 5987 `filename*` plus an ASCII fallback) and `X-Content-Type-Options: nosniff`, never under the recorded content type — which is why no type allowlist is needed for arbitrary uploaded content. Sizes are capped per file and per session (`SESSION_FILE_MAX_BYTES`, `SESSION_FILES_MAX_TOTAL_BYTES`), the per-file cap enforced while the upload is read so an oversized body is never buffered whole. A rejected file raises `SessionFileValidationError` → 422 `INVALID_SESSION_FILE`.

There is deliberately **no list and no delete endpoint**. Nothing needs them: the agent lists through the repository in-process, the chat rebuilds its download cards from persisted tool calls, and files go when the run does.

`services/session_file.py` splits the two concerns on purpose. `SessionFileStore` validates and persists — sanitizing names down to a bare filename, enforcing both caps, and *renaming* a colliding write rather than overwriting it, which is what makes "the agent can only add" true by construction. `SessionFileService` wraps it with `WorkflowExecutionAccessPolicy`. The agent tools (`infrastructure/session_file_tools.py`: `list_session_files`, `read_session_file`, `write_session_file`, execution-kind only) take the *store*, since they run inside a turn the policy already authorized — so there is no access check there to forget rather than one skipped on purpose.

The agent learns which files exist from the server, never from the client: the session runner reads the session's file list for every turn and injects it as a `Context` entry beside the workflow prompt.

---

### Workflow tasks

A workflow task is a single actionable item belonging to a `WorkflowExecution`, copied from the workflow's task templates at execute time and driven by the execution agent via [agent tools](#agent-task-tools). A run's task list is fixed once it is created: there is **no REST create or delete endpoint**, and `PATCH /workflow-tasks/{id}` touches only `status` / `errorKind` / `errorMessage` — a task's `title`, `description`, `dependsOnIds` and `toolBindings` are copied from the template and never change afterwards. Each task carries a `status` (`pending` | `in_progress` | `completed` | `failed` | `skipped`); tasks are listed in `createdAt` order. Deleting the parent `WorkflowExecution` cascades to its tasks.

Tasks form a **directed acyclic graph (DAG)**: each task may depend on other tasks in the same session through its `dependsOnIds` list (persisted as `(task_id, depends_on_id)` rows in the `workflow_task_dependencies` join table, where `depends_on_id` must precede `task_id`). Read responses include the resolved `dependsOnIds`. The edges are built when the templates are copied in (dependency targets must exist and belong to the same session, and a cycle — including a self-dependency — is rejected before the run is created) and cascade-delete with the parent execution.

Tasks may additionally bind **MCP tools** from [registered MCP servers](#mcp-servers) through their `toolBindings` list (`[{"mcpServerId": …, "toolName": …}]`, persisted in the `workflow_task_tool_bindings` join table), also copied from the template at execute time. Read responses include the resolved `toolBindings`. Bindings cascade-delete with their task, while a referenced MCP server cannot be deleted (`409 CONFLICT_REFERENCED`). At execution time the agent may only invoke bound tools via the `call_mcp_tool` proxy (see [Agent task tools](#agent-task-tools)).

#### Agent task tools

Skill-bound agents are built in one of three roles (`AgentKind` in `infrastructure/agent.py`), each with its own instruction and toolset, and the `AgentRegistry` caches one agent per `(skill_id, commit_sha, kind)`:

- **`initial_design`** — the unattended background run of "Generate workflow". No A2UI toolset (no client is connected); tools: `register_task_templates`, `list_task_templates`, `list_mcp_tools`.
- **`design`** — the interactive [design session](#design-sessions) chat. Tools: the full task-template set plus `list_mcp_tools`; never executes, and has no approval or MCP-invocation tools.
- **`execution`** — a workflow execution's session. The tasks come pre-copied from the templates, so there is no bulk registration and no design-approval wait: the instruction says to **begin executing immediately**. Tools: task inspection (`list`/`get`) and status advancement (`update_workflow_task`) — it cannot add, remove, or restructure the run's tasks — plus the approval tools, the MCP proxies, the session-file tools, and `suggest_replies`.

| Tool | Kind | Purpose |
|---|---|---|
| `register_task_templates` | design | Register a whole set of task templates as a DAG in one call (each entry has a `key`, `title`, optional `depends_on` referencing other keys, optional `tools` binding MCP tools) |
| `create_task_template` / `list_task_templates` / `get_task_template` / `update_task_template` / `delete_task_template` | design | Refine the workflow's task templates (no status field) |
| `list_workflow_tasks` | execution | List the current session's tasks (id, title, status, `dependsOnIds`, `tool_bindings`), in creation order |
| `get_workflow_task` | execution | Fetch one task in the current session |
| `update_workflow_task` | execution | Advance a task's status (`pending` → `in_progress` → `completed`/`failed`/`skipped`); on `failed`, also record `errorKind` / `errorMessage`. Status is the only field a run may change |
| `request_approval` | execution | Create a `pending` [Approval](#approvals) for the current session, linked to the task the approval takes effect from (`workflow_task_id`, required — it covers that task and everything downstream of it up to the next approval, see [MCP tool certificates](#mcp-tool-certificates)), addressed to exactly one of `approver` (a user) or `approver_group_id` (a user group), and raise an `approval_request` notification per eligible recipient; returns the `approval_id` to pass to the client-side `render_approval` tool |
| `get_approval` | execution | Fetch the current state of an approval in the current session (to re-check a decision) |
| `list_users` | execution | List the registered users (id, username, name, email; system and soft-deleted users excluded) so the agent can choose an `approver` id for `request_approval` |
| `list_user_groups` | execution | List the tenant's user groups that have at least one member able to approve (id, name, description, `eligible_approver_count`) so the agent can choose an `approver_group_id` for `request_approval` |
| `list_mcp_tools` | design + execution | Discover the tools advertised by every [registered MCP server](#mcp-servers) (queried live and concurrently; per-server failures are isolated) |
| `call_mcp_tool` | execution | Invoke an MCP tool bound to the task currently `in_progress`; calls to unbound tools are rejected with an error listing the allowed tools |
| `suggest_replies` | execution | Name two to four short replies the user is likely to give, called right before the agent stops to wait for them (a question, an input request, a `render_a2ui` surface). Stores nothing and returns a bare ack: the frontend reads the list from the persisted call's arguments and shows it as one-click drafts under the chat input, live and on reload alike (`frontend/src/lib/replySuggestions.ts`, `deriveSuggestions` in `chatSlice.ts`) |

`request_approval` and `call_mcp_tool` are the two tools a draft run may **mock** — see [Tool mocks](#tool-mocks). A mocked call returns the configured result with `"mocked": true` and performs none of the tool's side effects. It is still authorized first: a mocked `call_mcp_tool` targeting an unbound tool is rejected exactly like a real one.

The task tools resolve the current run by mapping the ADK session id (the AG-UI thread id) back to the owning record — the `WorkflowExecution` primary key for execution tools, the `Workflow` (matched on its design session's `session_id`) for design tools — and reject access to records belonging to other sessions. The two MCP proxies split along the same line: `list_mcp_tools` serves both kinds, so it resolves only the tenant and accepts either record, while `call_mcp_tool` has to check the run's in-progress tasks and therefore still requires a `WorkflowExecution` (a task template may bind tools, but only a run may invoke them). They live in `infrastructure/workflow_task_tools.py`, `infrastructure/task_template_tools.py`, `infrastructure/approval_tools.py`, and `infrastructure/mcp_tools.py` and are attached to the agent in `infrastructure/agent.py` only when a skill is bound. Neither MCP tool reaches a server itself: both hand a request to the [MCP gateway](#mcp-gateway), which resolves the caller, runs its policy chain, expands the server's secrets, and only then opens one connection per call through the shared adapter in `infrastructure/mcp_client.py` — a streamable HTTP session (30-second timeout) or a freshly spawned child process (120-second timeout), depending on the server's transport.

The approver's actual approve/reject decision is written from the frontend via `PATCH /api/v1/approvals/{id}` (not an agent tool), and surfaces to the agent as the result of the client-side `render_approval` tool. See [Approvals](#approvals).

The task read and status-update endpoints — list-for-an-execution (ordered `created_at` ASC then `id` ASC), get, and `PATCH` — are in the [API reference](http://localhost:3000/api-doc). A rule the spec does not spell out: `WorkflowTaskUpdate` carries only `status` / `errorKind` / `errorMessage`, so a `PATCH` body that also sets `title`, `description`, `dependsOnIds`, `toolBindings` or `workflowExecutionId` is accepted but those fields are silently ignored — a run's task list is not editable through the API.

#### MCP gateway

`infrastructure/mcp_gateway.py` is the single point through which the agent reaches a tenant's [registered MCP servers](#mcp-servers). It owns the four things the two ADK tools each used to own a copy of: **authentication** (which tenant and which run is calling), **authorization** (a chain of policies consulted before every operation), **stubbing** (answering an authorized call from the run's [tool mocks](#tool-mocks)), and **credential injection** (expanding the server's `${secret:NAME/KEY}` placeholders, through `mcp_connection.py`).

It decides *whether* a call may happen. *Where* it happens is `infrastructure/mcp_executor.py`'s question — see [the MCP proxy](#mcp-proxy) below. Everything on the gateway's public surface is a plain serializable value object or an MCP wire type, with no `ToolContext`, `AsyncSession`, or ORM row crossing it, which is what let that seam be added without reshaping anything.

- **Authentication** is `AgentRunAuthenticator`, which trusts the caller's ADK session id without verification — the caller is a run this very process is driving, so the id has no channel to be forged over — and maps it to a tenant (and, for an execution run rather than a design session, to a `WorkflowExecution`) through `repositories/tenant_bootstrap.py`. What it *does* verify is the [tool certificate](#mcp-tool-certificates), when one is presented: the chain back to this deployment's root, the validity window, and the certificate's shape. This is still the seam a transport-level mTLS check lands in; the certificate handling already produces the same verified credential either way.
- **Authorization** is the `McpPolicy` protocol: veto-only (allow by returning, refuse by raising `McpPolicyDeniedError`), consulted in registration order, short-circuiting on the first denial. Policies live in `infrastructure/mcp_policies.py` and are registered in `default_policies()`. There is one `authorize` method rather than one per operation so that a policy cannot accidentally guard only half the surface — skipping an operation is an explicit early return.
- **The first policy** is `InProgressToolBindingPolicy`, which carries the rule described above: a call may only target a tool bound to a task currently `in_progress` in the run. It deliberately does not restrict *listing*, since design is where bindings are decided. It runs **before** the server row is loaded, so a call naming an unregistered and unbound server is reported as unbound rather than as unregistered.
- **The second policy** is `TaskCertificatePolicy`, the [certificate gate](#mcp-tool-certificates): **every** call must present a valid certificate issued for one of the `in_progress` tasks binding the target tool, prove it holds that certificate's key, and the certificate's own signed grant must cover the tool. There is no exemption — a task nobody approved presents the grant its run's initiator took out for it. Registered after the binding policy so the cheaper denial short-circuits first.
- **The third policy** is `ApprovedArgumentsPolicy`, the argument gate. Where `TaskCertificatePolicy` establishes that something signed authorized this *tool* for this task, this one holds the *call* to what the approver approved: each governing approval's `approvedCalls` declaration is matched against `ctx.arguments` by `infrastructure/approved_calls.py`. **Every** governing approval must permit the call, matching the rule `_assert_grantor_still_authorizes` already applies to their statuses — a merge of two gated branches is authorized by both approvers or by neither. An initiator grant (`binding.approval_id is None`) is skipped: there is no approver to have deviated from, and `TaskCertificatePolicy` has already refused an initiator grant for any approval-governed task. An approval with an empty declaration is skipped too, which is what makes the rule safe to deploy over a running system; nothing new can reach that state, since `request_approval` now requires a declaration covering every tool the covered tasks bind that requires input approval. A tool the design exempted needs nothing of this policy either: `request_approval` recorded it in the declaration as an `unconstrainedArguments` entry, and `match_call` admits it there — so this rule never reads a binding's flag, and the declaration on the row stays the only thing it consults. Registered **last**: it is the most expensive rule, and it is the only one needing a `task_id` it can trust — the binding policy allows the *union* of every in-progress task's bindings, so only after the certificate check is `binding.task_id` something to resolve an approval from. Running it last also keeps a caller with no authority at all from learning what a declaration says.
- **Stubbing** is the `McpToolStub` protocol, consulted for `call_tool` only, and only *after* the chain has allowed it — so a [mocked](#tool-mocks) run rehearses the same authorization a real one faces. The implementation, `WorkflowExecutionToolStub`, answers from the run's snapshot. It has two methods rather than one: `stubs` reports whether a call is stubbed without side effects (the gateway asks before the chain runs, since the answer decides whether a refusal is audited), and `answer` consumes one of the run's ordered responses. Unlike an audit failure, an exception here is *not* swallowed — falling through to the real tool is the one outcome a stub must never produce.
- **Every call that reaches a server is audited.** The `McpAuditSink` protocol receives each `call_tool` verdict, allowed or refused; `infrastructure/mcp_audit.py` appends it to `mcp_tool_invocations`. Two things are deliberately absent: listings, which have no side effect and would bury the calls that do, and stubbed calls in either direction, which were never going to reach a server. A sink that raises is logged and swallowed: auditing must never turn an allowed call into a refused one.
- **The gateway owns the database session** and closes it before any network or subprocess call — a stdio spawn can hold the caller for two minutes, which must not pin a database connection. A policy's `db` is valid only while its `authorize` runs.
- **A server may ask a question mid-call** — see [MCP elicitation](#mcp-elicitation) below. The gateway hands the executor a handler bound to the run (`McpElicitor`, implemented by `infrastructure/mcp_elicitation.py`) for a real call only: a stubbed call reaches no server, and a gateway built without an elicitor (as in tests) lets no server ask.

`GET /api/v1/mcp-servers/{id}/tools` — the admin tool catalog — does not go through the gateway (nothing about it belongs to a run), but it does go through the same **executor**, so a stdio server it queries is launched wherever the deployment launches them.

The run's own audit trail is readable at `GET /api/v1/workflow-executions/{id}/tool-invocations`, gated by the same read access as the run's tasks. It lists exactly what the gateway decided on — the raw arguments are never stored, only their digest.

#### MCP elicitation

An MCP server may stop partway through `tools/call` and ask the client something (`elicitation/create`): a message and a form of flat primitive fields. The Azure MCP Server does it before every operation on a Key Vault secret. A2Flow answers by putting the question to the run's initiator in the chat while the call — and the turn — stays open.

Only a tool a task binds with `elicits` (`ToolBinding.elicits`, set by the design agent) may ask, and such a task starts only when the initiator is there to answer, so the wait is short rather than bounded by a person noticing a notification:

| Piece | Role |
|---|---|
| `infrastructure/workflow_task_tools.py` | `update_workflow_task(in_progress)` on a task with an `elicits` binding is held back unless the calling session's `pending_input` is a `message` whose `acting_user_id` is the initiator — the session screen's **Resume** button is exactly such a message. Held back, it records `ExecutionSession.initiator_task_id`, notifies the initiator (`elicitation_request`), and tells the agent to end its turn; `services/session_settle.py` then settles the session as `waiting_for_initiator`. Queued input clears the field |
| `infrastructure/mcp_gateway.py` | Hands the executor an elicitation handler only when an `in_progress` task of the calling session binds the tool with `elicits`; any other call keeps the capability unadvertised |
| `infrastructure/mcp_client.py` | `call_server_tool(..., on_elicit=...)` passes the handler to `ClientSession(elicitation_callback=...)`, which is what makes the session advertise the capability. The operation's `asyncio.timeout` is paused (`Timeout.reschedule`) for as long as the handler takes; without a handler the capability is not advertised and the SDK refuses the request |
| `infrastructure/mcp_elicitation.py` | `SqlElicitationBroker`: records the question in `mcp_elicitations`, appends an `ACTIVITY_SNAPSHOT` (`activityType: "mcp_elicitation"`) to the running turn's `session_stream_events`, then polls the row until it is answered or `expires_at` (`MCP_ELICITATION_TIMEOUT_SECONDS`) passes. Polling, because the answer may land on another replica. A URL-mode question is declined |
| `services/mcp_elicitation.py` | `GET` / `POST …/sessions/{sid}/elicitations/{id}[/answer]`. Reading follows the run's read access; answering is the initiator's alone (no super-admin bypass, like an A2UI form), validates an `accept`'s content against the stored schema with `jsonschema` (`422 INVALID_SESSION_INPUT`), and is a compare-and-set out of `pending` (`409 ELICITATION_ALREADY_ANSWERED`) |
| `infrastructure/agent.py` | Passes `AGENT_TURN_TIMEOUT_SECONDS` to ag-ui-adk as `execution_timeout_seconds`, whose 600-second default counts from the turn's start and would cut a waiting turn off |

The answer is not chat input: `/input` refuses a `running` session, and the turn that is waiting is what picks the answer up. Holding the call open costs one session-runner slot and one database connection per waiting turn — for as long as the initiator, already in the chat, takes to answer.

#### MCP proxy

A registered MCP server is third-party code: a stdio one is launched as a child process, a remote one is reached over the network. Doing either in the backend process puts that code beside `DB_URL`, the secret encryption key, the Vault credentials and the LLM API keys. `compose.yml` therefore runs it in a container of its own, which holds none of them.

| Module | Role |
|---|---|
| `infrastructure/mcp_executor.py` | The seam. `LocalMcpExecutor` opens the connection in this process — the default, and what a local `uvicorn main:app` and the test suite use. `RemoteMcpExecutor` hands the operation to the proxy. Selected by `MCP_PROXY_URL` |
| `infrastructure/mcp_connection.py` | Resolves an `MCPServer` row and its `${secret:…}` / `${gcp-token:…}` placeholders into a connection spec. Stays on this side: only the resolved values for the one server being called cross over, which is why the far side needs neither the Fernet key, nor Vault, nor a Google credential |
| `infrastructure/google_token.py` | Mints the Google OAuth 2.0 access token a `${gcp-token:…}` placeholder stands for, from the credential JSON the referenced secret entry holds |
| `infrastructure/mcp_client.py` | The transport, and the module that actually runs in the proxy. Deliberately free of the ORM — its imports are the MCP SDK, httpx, and a few small modules of ours |
| `infrastructure/mcp_sandbox.py` | Wraps every stdio launch in a bubblewrap sandbox of its own when `MCP_SANDBOX_DIR` is set — see [Per-launch sandbox](#per-launch-sandbox) below |
| `infrastructure/mcp_transport_tls.py` | Issues the TLS material for the hop, at backend startup, from the same root that signs tool certificates |
| `mcp_proxy/` | The proxy process itself: `app.py` (its endpoints and a health probe), `auth.py` (what it checks), `__main__.py` (the listener) |

##### Per-launch sandbox

The proxy keeps third-party code away from the backend's credentials, but every tenant's stdio servers still start in that one container, as one Unix user — and a `script` server is code a tenant wrote. So `mcp_client._transport_streams` runs each stdio launch through `mcp_sandbox.wrap()` whenever `MCP_SANDBOX_DIR` is set (`compose.yml` sets it; the proxy's `__main__` refuses to start without it, and probes one launch at startup so a container missing the security options below fails there instead of on every call):

| `bwrap` flag | What it closes |
|---|---|
| `--unshare-all` + `--proc /proc` | Own user/PID/IPC/UTS/cgroup namespaces and a fresh `/proc`: another launch's `/proc/<pid>/environ` and `cmdline` — resolved secrets, `${env:NAME}`-expanded `argv`, a script's source — are invisible |
| `--die-with-parent` | When the call ends, PID 1 of the namespace dies and the kernel kills everything inside, including a grandchild that `setsid`-escaped the SDK's process-group kill |
| `--ro-bind / /` | The runners, `/app`, and `.venv` are read-only, so no launch can rewrite what the next one executes |
| `--tmpfs /var/lib/a2flow` | Hides the proxy's own TLS private key |
| `--bind <MCP_SANDBOX_DIR>/<tenant_id> /home/a2flow` | `HOME`. npx's, uv's and the script runners' package caches all live under it, so they are shared within a tenant and never across tenants |

The network namespace stays shared (`--share-net`): reaching the outside world is a server's job, and the proxy's Docker network already keeps it off `db`. `tenant_id` rides in `StdioConnectionSpec`, inside the signed connection spec, so a request cannot be redirected into another tenant's home; `wrap()` refuses anything that is not a UUID.

Inside a container, bubblewrap needs `seccomp=unconfined`, `apparmor=unconfined` and `systempaths=unconfined` (the last for the fresh `/proc`), which `compose.yml` grants to `mcp-proxy` alone. A local `uvicorn main:app` leaves `MCP_SANDBOX_DIR` unset and launches unsandboxed — `bwrap` does not exist on Windows or macOS.

**A call is a WebSocket.** `/call-tool` is a WebSocket endpoint: the backend (`websockets` client, same mTLS context) sends the signed `ExecutorCallToolRequest` as the first message, and the proxy sends `ExecutorCallFrame`s back — any number of `elicit` frames, one per question the server asks, each answered by an `ExecutorElicitationAnswer` on the same socket, then one `result` or `error` (a refusal before the call starts is an `error` frame too). The answer needs no signature of its own: it rides the mutually authenticated connection the signed call was made over. Nothing about a call outlives its socket, so the proxy may run as any number of replicas. Without `"elicit": true` on the request the proxy does not advertise the capability at all.

**Two things guard the hop, and neither is redundant.** The listener runs with `CERT_REQUIRED` against the root CA, so nothing without a certificate this deployment issued opens a connection at all. But TLS authenticates a *connection*, not the operations flowing down it — and uvicorn does not implement the ASGI TLS extension, so a handler cannot read the peer certificate anyway. Every request therefore carries its own evidence:

- **a sender block** on every request: the backend's own service certificate (SAN `urn:a2flow:service:backend`) and a signature over `request_digest`, which includes the connection spec;
- **a tool certificate** on every call, with the proof of possession covering that call, whose signed grant must name the target `(server, tool)`.

The two are made by different keys and answer different questions. A tool certificate's grant names an `mcp_server_id`, which says nothing about the command or URL the proxy would run — without the sender signature a request could keep a valid grant while pointing the proxy at someone else's `npx` package.

**The proxy is not a second authority.** It re-checks what is answerable without state — issuer, validity window, possession, grant — and cannot answer the rest: whether the task is still `in_progress`, whether the approval still stands, whether the certificate was revoked. Those stay with the gateway, next to the database that knows.

`backend/Dockerfile` builds both images, selected by `target:`; only the `mcp-proxy` stage carries Node.js, since only it launches an MCP server.

---

### Tool mocks

A **tool mock** stands in for one tool during a **draft** workflow run: the tool is not called, a configured result is returned instead, and none of its side effects happen. This is what makes a pre-publish test run safe to repeat — no request reaches the external MCP server, no `approvals` row is written, and nobody is emailed.

Mocking is **per tool**, not per run. A workflow that searches a system and then writes to it can stub only the write, so the dry run still exercises the real read and the agent still reasons over real data.

- **The definitions live in `mcp_tool_mocks`** (`models/mcp_tool_mock.py`), managed at `/api/v1/mcp-tool-mocks` — writes need `developer`, the same role that registers MCP servers. A mock names its target as `(mcpServerId, toolName)`; `mcpServerId` is `null` for a built-in A2Flow tool, of which `request_approval` is currently the only mockable one.
- **`responses` is ordered by call ordinal.** The first entry answers the run's first call to that tool, the second its second, and so on; past the end the last entry repeats, so a single-entry mock behaves as a constant. That ordering is what lets one mock express a scenario — approve the first request, reject the second. Each entry is `structured` (a JSON object placed in the result's `structuredContent`), `text`, or `error`.
- **A run snapshots the mocks it uses.** `POST /api/v1/workflows/{id}/execute` takes an optional `toolMockIds`, accepted only while the workflow is `draft` (`409 WORKFLOW_NOT_RUNNABLE` otherwise), and copies what each mock currently says onto `workflow_executions.tool_mocks`. Editing or deleting a mock afterwards cannot change how an existing run behaves — and, more to the point, cannot silently turn a stubbed call back into a real one.
- **For MCP tools the stub sits inside the gateway, behind the policy chain.** `WorkflowExecutionToolStub` (`infrastructure/tool_mocks.py`) implements the gateway's `McpToolStub` hook, which `call_tool` consults only *after* the [policy chain](#mcp-gateway) has allowed the call. A stubbed run therefore rehearses the real one: the tool must still be bound to a task the run has in progress, and the call must still present that task's certificate. What the mock skips is the one thing with an effect outside A2Flow — the upstream call. The built-in `request_approval` calls `resolve_mock` directly instead, since it writes to `approvals` rather than reaching a server.
- **A stubbed call leaves no `mcp_tool_invocations` row, allowed or refused.** That table records the calls that reached (or were stopped on their way to) a real MCP server; a row for a call that was always going to be answered from a snapshot would misread in either direction. This is why the stub hook has two methods — the gateway must know whether a call is stubbed *before* deciding whether to audit a refusal, and finding that out must not consume one of the run's ordered responses.
- **A mocked result is marked.** Every stubbed payload carries `"mocked": true`, which is what the execution agent's instruction keys on (trust the result, follow its `note`) and what the chat UI shows as a `Mocked` badge. `request_approval`'s mocked result adds a `note` telling the agent not to call `render_approval` and not to poll `get_approval`, so a test run reaches a decision without a human.
- **Validation still runs.** A mocked `request_approval` still checks that the destination is a real, eligible approver and that the named task belongs to the current run — a mock skips the side effects, not the checks — so a misconfigured workflow fails in a dry run the same way it would for real.

Because a mocked call is invisible to the audit table, the place to inspect one is the run's chat transcript: every tool line there expands to show the call's arguments and its result.

---

### MCP tool certificates

**Every** proxied `call_tool` must present a short-lived X.509 certificate issued for the task making it; `TaskCertificatePolicy` refuses the call otherwise. A task gets one through exactly one of two paths, recorded in the row's `grant_kind`:

| `grant_kind` | Issued when | `granted_by` | `approval_id` |
|---|---|---|---|
| `approval` | the task goes `in_progress` and every approval **governing** it is granted | the approver who decided | the governing approval |
| `initiator` | the task goes `in_progress` and no approval governs it | the run's `initiator_id` | `NULL` |

The second path is what "the applicant approved it themselves" means in the schema: nobody was asked to weigh the task, so the person who executed the workflow authorizes its bound tools, and the audit trail says so in as many words. A governed task still **closes** until its approval is granted — the grants already held by the tasks a new approval covers are revoked (`superseded_by_approval`) when it is requested, and the policy refuses an initiator grant for any governed task regardless, so a run cannot start a task, pocket its certificate, and only then ask for the decision it was supposed to wait for.

Both paths issue at the moment the task starts, not at the moment of the decision. That is what lets one approval cover a chain of tasks: each gets its own validity window, so the chain does not have to finish inside the one opened by the approver's click. `McpToolCertificateService.issue` covers the other end of the same rule — when an approval is granted, any task it governs that is *already* `in_progress` (typically the step that asked and is waiting) is issued its certificate there and then, since nothing else will start it again.

The gateway is still in-process, so the presenter (`infrastructure/mcp_credentials.py`) and the verifier (`infrastructure/mcp_gateway.py`) share a process and a database, and the proof-of-possession signature proves nothing there that an attacker who already owns the backend could not forge. What it buys is four concrete things:

1. **A fail-closed enforcement point.** The approval gate used to consist of the LLM's system instruction and the frontend declining to resume the run. Neither is a server rule. This is.
2. **A frozen grant.** The certificate's `subjectAltName` carries the tools the task had bound *at the moment it was issued* — when the approver decided, or when the task went `in_progress`. A run's tasks and their `tool_bindings` are copied from the workflow's published templates at execute time and the execution agent cannot edit them, but a rule that re-read the bindings at call time would still trust whatever the row said then — a later re-publish or a `discard-changes` restore, say — so it could be widened out from under the approver. The signed grant cannot: it is never re-signed. This closes a real escalation path, and it closes it on both grant kinds. The practical consequence, spelled out in the agent-facing docs of `register_task_templates` / `update_task_template`: **bind a task's tools into the template before the workflow is published**, because a run cannot add them afterwards.
3. **A verifiable audit trail.** Each decided call records the certificate serial together with the exact bytes signed for it, so `mcp_tool_invocations` can be re-verified later against the root's public half alone.
4. **A credential that crosses a real boundary.** Certificates carry `clientAuth` and a P-384 key, so the same material a task presents to the gateway is what authenticates the connection to the [MCP proxy](#mcp-proxy) and is re-verified there — across a container boundary, where the signature does carry weight.

**Which tasks an approval covers** is the nearest-approval rule in `infrastructure/approval_scope.py`, a pure module both the gate and the grant read: a task is governed by the first approval found at or above it in the run's `depends_on` graph. An approval therefore covers the task it names **and every task downstream of it, up to the next approval**.

```
approval A                     approval B
    |                              |
    v                              v
[ask] --> [launch] --> [tag] --> [ask] --> [delete]
 {A}        {A}         {A}       {B}        {B}
```

That is why `request_approval`'s `workflow_task_id` is required but no longer has to name the acting task: a design agent naturally emits the request as a step of its own ("Request approval" → "Launch instance"), and naming that step is now the intended shape — the decision reaches the steps that follow it. Three consequences:

- **A merge is fail-closed.** A task reachable from two gated branches is governed by both approvals, and *every* one of them must be `approved` before it may call anything. One approver clearing their own branch does not speak for the other's.
- **The graph is re-read on every call**, not trusted from the certificate. An approval requested *after* a certificate was issued takes its task over immediately, and the outer approval's grant is refused from that moment (`the approval this tool certificate carries no longer governs this task`).
- **A covered task's `tool_bindings` are frozen** — as are every task's, in fact: they are copied from the workflow's template at execute time and the REST API exposes no way to change them (or a task's title, description or dependencies) on a run. This closes the gap a lazily-signed certificate would otherwise open, where an edit between the decision and the covered task's start could widen what the decision goes on to authorize.

One row gates one task: a task carrying several `Approval` rows (a rejection followed by a re-request) is gated by the unresolved one, or by the most recent when none is unresolved — the same rule `SqlApprovalRepository.get_for_task` applies, so a rejection cannot wedge a task that has already been re-asked.

| Piece | Where |
|---|---|
| Root CA — generation, loading, leaf signing | `infrastructure/mcp_ca.py`, table `mcp_certificate_authorities` |
| Certificate grammar, digest, verification (all pure) | `infrastructure/mcp_certificate.py` |
| Which approval governs which task (pure) | `infrastructure/approval_scope.py` |
| Issuing and revoking | `services/mcp_tool_certificate.py`, table `mcp_tool_certificates` |
| Presenting (the caller side) | `infrastructure/mcp_credentials.py` |
| Enforcing | `TaskCertificatePolicy` in `infrastructure/mcp_policies.py` |
| Auditing | `infrastructure/mcp_audit.py`, table `mcp_tool_invocations` |

**One root for the whole platform.** A per-tenant CA would add key material without adding a boundary: verification compares the tenant in the certificate's binding URN against the tenant the gateway derived independently from the session id, so a certificate minted for tenant A is refused in tenant B regardless of which key signed it. The root's private key is stored as Fernet ciphertext under the same key as [local secrets](#secrets); losing that key stops new certificates from being issued.

**What a certificate claims** is carried entirely in `subjectAltName` URI entries — A2Flow holds no private enterprise OID arc, and inventing one would be indistinguishable from someone else's. Exactly one binding URN — `urn:a2flow:binding:tenant/T/execution/E/task/K/approval/A` for an approver's grant, `.../initiator/U` for the run initiator's own — plus one grant URN per tool (`urn:a2flow:tool:SERVER/TOOL`). Both are percent-encoded, because `ToolName` places no character restriction on a tool name.

**Revocation is not the only stop.** Verification also re-reads the grantor on every call — which approvals now govern the task and whether all of them are still `approved`, or the run's current `initiator_id` and whether an approval has since claimed the task — so a grant that stopped applying after issuance is refused even if nothing stamped `revoked_at`. There is no scheduler in this codebase, so nothing here depends on a timer.

`GET /api/v1/approvals/{id}/certificates` reports what an approval authorized (approval-backed grants only; `GET /api/v1/mcp-tool-certificates` spans both kinds) — one row per covered task, each with its serial, validity window, revocation state, and the granted tools parsed back out of the signed certificate. The private key and the certificate body are never serialized. The list grows as the run advances and is legitimately empty until the first covered task starts, so it returns `[]` rather than a 404.

---

### Audit read APIs

Three admin-gated, read-only surfaces back the frontend's `/audit` section. All of them use `require_roles(Role.admin)` (so `super_admin` passes through `has_role`'s bypass) on **every** route, reads included — unlike most resource routers, which leave `GET` open to any authenticated caller. Each spans every record in the acting tenant, so the participant-level access that gates the narrower per-record views is not sufficient here.

| Routes | Returns | Repository |
|---|---|---|
| `GET /api/v1/mcp-tool-invocations`, `.../{id}` | `MCPToolInvocation` | `repositories/mcp_tool_invocation.py` |
| `GET /api/v1/mcp-tool-certificates`, `.../{id}` | `McpToolCertificateRead` | `repositories/mcp_tool_certificate.py` |
| `GET /api/v1/impersonation-events`, `.../{id}` | `ImpersonationEventRead` | `repositories/impersonation_event.py` |

None of the three has a Create, Update, or Delete route, which is what keeps the trails append-only. All accept the shared pagination / sort / filter query params and are built on `CurrentTenantScopeDep`, so a platform-scoped `super_admin` may send `X-Tenant-Id: __all__` to read across every tenant.

`mcp_tool_invocations` and `mcp_tool_certificates` rows carry `workflowExecutionId`, `workflowTaskId`, and `approvalId` but no inlined name for any of them. The frontend resolves `workflowExecutionId`/`approvalId` through the already-flat, already-tenant-wide `GET /workflow-executions` and `GET /approvals`, filtered by `id:in:`. `WorkflowTask` had no equivalent flat surface — only `GET /workflow-tasks/{id}` and the execution-scoped `GET /workflow-executions/{id}/workflow-tasks` — so `GET /workflow-tasks` (`routers/workflow_tasks.py`) was added, gated the same `admin`-or-`super_admin` way as the three surfaces above, for the same `id:in:` name-resolution use.

The narrower views they complement are unchanged: `GET /workflow-executions/{id}/tool-invocations` (one run, open to that run's participants) and `GET /approvals/{id}/certificates` (one approval's covered tasks, open to any authenticated caller — it reaches only approval-backed certificates, never the ones a run's initiator granted itself).

**`mcp_tool_certificates` list.** `SqlMcpToolCertificateRepository.list` passes `readable=McpToolCertificateRead` so `certificate_pem` and `private_key_encrypted` resolve as unknown fields — a client cannot use "which rows match" as a blind oracle on key material it never receives. `McpToolCertificateService.list` parses each row's grants back out of its PEM, the same as the single read, so a page costs a page of X.509 parses and the response can never report a grant that differs from what was signed.

**`impersonation_events` scoping.** This table has no `tenant_id` — it references users, which are platform-scoped — so the audit reads scope rows by an `IN` subquery over `users` on `target_user_id`, filtering the *impersonated* user's tenant. Filtering on the target rather than the actor is what makes a platform-scoped `super_admin`'s session visible to the tenant whose data it touched: the actor carries no `tenant_id` at all. The subquery is used in place of a join so the statement stays a scalar `select`, which is what `apply_filters`/`apply_sort` resolve field names against; the target's tenant is then attached in one further query and surfaced as `ImpersonationEventRead.target_tenant_id`. That field has no column behind it, so it is not filterable or sortable. The three write methods stay unscoped as they always were, so this is not a fourth entry in the audited list of tenant-unscoped repositories.

`ImpersonationEventRead` exists because `ImpersonationEvent` inherits plain `SQLModel` rather than `BaseEntity`: it carries neither the camelCase alias generator nor the `Z`-suffixed datetime serialization the generated frontend Zod schemas require.

**Outgoing email.** `GET /api/v1/outbound-emails` and `.../{id}` moved from `super_admin` to `admin` alongside these three, since the queue is part of the same audit trail. `DELETE` stays at `super_admin`: discarding a dead letter destroys evidence. See [Outgoing email queue](#outgoing-email-queue).

---

### Notifications

Per-user notifications surfaced in the frontend's toolbar bell. Notifications are generated as side effects of workflow activity — the generation job raises a `workflow_draft_ready` when the initial task templates land, `request_approval` raises an `approval_request` addressed to the designated approver — or one per eligible member when the request is addressed to a group, and the final `update_workflow_task` that drives every task to a terminal state raises a one-shot `execution_completed` addressed to the user who started the run. Both endpoints below are scoped to the authenticated user; the list never accepts a `user_id`, and reading or marking another user's notification returns `404 NOT_FOUND`.

Each notification stores a `type` (`workflow_draft_ready` / `workflow_generation_failed` / `approval_request` / `execution_completed`), `title`, optional `body`, the linked `workflowExecutionId` or `workflowId`, and a `read` flag. Rows cascade-delete with their recipient user and their linked `WorkflowExecution` or `Workflow`.

Every one of those producers writes through `services/notification_dispatch.py::NotificationDispatcher` rather than calling `NotificationRepository.create` directly. The dispatcher persists the row and, when [system settings](#system-settings) have SMTP enabled, queues an email for the recipient — **in the same transaction** (see [Outgoing email queue](#outgoing-email-queue)). It skips recipients there is no point mailing — the seeded system user, disabled or soft-deleted accounts, accounts whose address is unverified, and accounts with no address — before anything is queued. Everything on the email side is wrapped in a blanket `except Exception` and logged, so a misconfigured deployment degrades the feature to in-app notifications instead of breaking the workflow operation that raised one.

The dispatcher is the one service in this codebase that holds an `AsyncSession` as well as its repositories. That is deliberate: writing the notification and its email in two commits would leave a window where a crash produces a notification whose email was never queued, which is the exact failure the queue exists to remove. `NotificationRepository.stage` and `OutboundEmailRepository.stage` both add without committing, and the dispatcher's single commit decides that either both rows exist or neither does.

The dispatcher also exposes `exists_for_session` as a pass-through, which is what lets it stand in for the repository inside `services/workflow_execution_completion.py::evaluate_completion`. Callers running outside FastAPI's request scope (the ADK tools in `infrastructure/workflow_task_tools.py` and `infrastructure/approval_tools.py`, and the design job in `services/workflow_design.py`) build one with `build_notification_dispatcher(db, tenant_id=...)`; request-scoped callers inject `NotificationDispatcherDep`. The two `infrastructure/*_tools.py` modules import it lazily, for the same reason they already defer `evaluate_completion`: touching `services` at import time closes a cycle back through `infrastructure.agent`.

---

### System settings

`GET` / `PATCH /api/v1/system-settings` plus `POST /api/v1/system-settings/smtp/test`, all gated behind `super_admin` — reads included, like [tenants](#tenants). The routes deliberately do **not** depend on `CurrentTenantIdDep`: a super admin is platform-scoped, so that dependency would raise `ForbiddenError` unless a tenant happened to be selected, locking out the only callers allowed here.

`SystemSettings` is a singleton table (`BaseEntity` only, no `TenantScoped`) whose primary key is pinned to `SYSTEM_SETTINGS_ID` by `ck_system_settings_singleton`, and whose row is seeded at startup by `infrastructure/bootstrap.py::seed_system_settings`. Seeding it up front rather than lazily is what lets every reader assume it exists.

`smtp_password` is write-only: `SystemSettingsService` encrypts it with the shared `SecretCipher` before it reaches the repository, and responses use `SystemSettingsRead`, which drops it in favor of a `smtpPasswordSet` flag — the same pattern as `SecretRead.keys` and `User.password`. An empty submitted value means "keep the stored ciphertext", so a blank field in the admin form is non-destructive. The cross-field rules (a host and sender address are required once `smtp_enabled` is true; a username needs a password) are checked against the *merged* result in the service and raise `422 INVALID_SYSTEM_SETTINGS`, since a PATCH body alone cannot know the effective configuration.

`infrastructure/email_sender.py` is the adapter. It uses the standard library's blocking `smtplib` on a worker thread (`asyncio.to_thread`) rather than adding an async SMTP dependency, selects `SMTP_SSL` / `SMTP` + `STARTTLS` / plain per `smtp_security`, and wraps every transport failure in `EmailSendError` — whose reason is logged server-side and never returned to a client, mirroring `McpConnectionError`. `SmtpEmailSender.session()` keeps one connection open across a batch of messages (what makes draining the queue cheap) and reconnects once if an idle relay hung up; `SmtpEmailSender.send()` is the one-shot form the test-send endpoint uses. `EmailSendError.permanent`, set from the `smtplib` exception type by `is_permanent_failure`, is what tells the queue worker whether retrying could ever help — note that `SMTPAuthenticationError` counts as *transient* despite its 5xx code, because an admin fixing the password makes the message deliverable again.

`smtp_host` uses its own constraint alias rather than `HttpUrl`, whose `assert_public_http_url` SSRF guard would reject exactly the value it legitimately holds: a relay on `localhost` or a private subnet. It is never fetched server-side on a caller's behalf.

`max_tenants` caps how many tenants the deployment holds (`null` is no limit, and the column is `ge=1`). `SqlTenantRepository.at_capacity` compares it with the number of every `tenants` row, disabled ones included, and raises nothing itself: `TenantService.create` and `SignupService.request` / `complete` turn it into `409 TENANT_LIMIT_REACHED`, and `SignupService.available` reports sign-up as unavailable at the limit, which hides the sign-in page's link. The check is count-then-insert, so two creations racing can overshoot by one. The default tenant seeded at startup (`seed_default_tenant_and_admin_user`) skips it, and lowering the limit below the current count removes nothing.

`knowledge_conversions_per_tenant` is how many knowledge-document conversions one tenant may run at once in each server process (non-null, `ge=1`, 2 unless changed; a `null` in a PATCH is ignored). `KnowledgeIngestService._read` reads it before every conversion, so a change applies to the next one, and `infrastructure/knowledge_extract.py::_tenant_slot` holds a conversion past it on the event loop until one of that tenant's own ends — never another tenant's, since nothing caps conversions across tenants (a deliberate choice: total memory then grows with the number of tenants converting at once, about 1.1 GiB each at most). The count lives in process memory, so it is per replica, not per deployment.

`default_tenant_llm_mode` is the `llm_mode` a tenant starts with (non-null, `system_default` unless changed; a `null` in a PATCH is ignored). `TenantService.create` takes it when the request leaves `llmMode` out (`model_fields_set`, since the field has a default and an explicit `system_default` must still win), and `SignupService.complete` always does, through `SqlTenantRepository.default_llm_mode`. The default tenant seeded at startup is not read from it, which makes no difference on a fresh database. It changes no existing tenant, and has no environment override.

`privacy_policy_url` is the one system setting readable without a session: `GET /auth/login-options` returns it as `privacyPolicyUrl` on every host, and the sign-in and sign-up pages link to it. It is a `PrivateHttpUrl` (the server never fetches it, and the `http(s)://` pattern keeps a `javascript:` URL out of the link); `null` shows no link. `SystemSettingsService.privacy_policy_url` returns `None` rather than raising when the settings row is missing, so the sign-in page still loads.

The deployment's base URL is not a system setting. `APP_BASE_URL` is read from the environment only (`config.Settings.app_base_url`), validated as a bare http(s) origin at startup, and also supplies the defaults of `CORS_ORIGINS` and `SESSION_COOKIE_SECURE`.

---

### LLM settings

Which model the agents run on, and the API key it is reached with, are stored settings at two levels: the platform's (`system_settings.llm_model` / `llm_api_key`, edited through `PATCH /api/v1/system-settings`) and a tenant's own (`tenants.llm_mode` / `llm_model` / `llm_api_key`). Both keys are Fernet ciphertext written through `services/llm_settings.py::prepare_llm_fields` and are write-only on the wire (`llmApiKeySet` instead of the key; an empty string keeps the stored one, an explicit `null` clears it), exactly like `smtp_password`.

**Resolution.** `infrastructure/llm_settings.py::LlmSettingsResolver.resolve(tenant_id)` folds the two levels into one `ResolvedLlm(model, api_key)`. A tenant whose `llm_mode` is `system_default` gets the platform's values; one in `super_admin` mode gets its own **field by field** (an empty tenant model or key falls back to the platform's), and one in `tenant_admin` mode gets its own model and key and nothing else: until both are set, `resolve` raises `LlmNotConfiguredError` (`409 LLM_NOT_CONFIGURED`) and the tenant's agents do not run, so a tenant's admin can never run on the platform's model or key. `ensure_configured(tenant_id)` makes the same check from the tenant row alone, for a request that starts agent work and should refuse at once rather than fail in the background: generating or executing a workflow, a workflow session's input or consultation, and a knowledge source's ingest or removal. An empty platform model falls back to `DEFAULT_LLM_MODEL`. Nothing at run time reads the environment. A stored key that no longer decrypts raises `ValueError` rather than falling back to the platform's key, which would bill the wrong account. When neither level has a key, none is passed, and litellm / google-genai read the provider's own variable as they always did — which is also how credentials that are not one key (Vertex AI's ADC, Bedrock's IAM) keep working.

**Who writes.** `llm_mode` is a `TenantUpdate` field, so only a `super_admin` changes it (`PATCH /api/v1/tenants/{id}`, which may also write the model and key in any mode). `PATCH /api/v1/admin-settings` accepts `llm_model` / `llm_api_key` too, but `TenantService.update` answers `403 FORBIDDEN` unless the tenant's mode is `tenant_admin`, and `422 INVALID_TENANT` when the merged result would leave a model without a key or a key without a model (both empty is accepted, so the admin can save the screen's other settings). Switching a tenant into `tenant_admin` clears the stored model and key unless the same write sets them; `AdminSettings` reports `llmMode` so the screen knows whether to show the fields.

**Wiring.** `infrastructure.agent.resolve_model(llm)` turns a `ResolvedLlm` into what ADK takes: `LiteLlm(..., api_key=...)` for a `litellm:` model, `Gemini(model=..., client_kwargs={"api_key": ...})` for a bare Gemini name with a key, and the bare name otherwise. `AgentRegistry.get` takes `llm` as a **required** keyword and keys its cache on it, so an edit of the settings builds a fresh agent on the next request (the old one ages out of the capped cache) and no call site can silently run on the platform's LLM by forgetting it. Request-scoped services get a `LlmSettingsResolver` through `LlmSettingsResolverDep` (`WorkflowService`, `WorkflowExecutionService`, `WorkflowDesignService`, `POST /agent`); background code builds one on its own session (the design job in `services/workflow_design.py`, `SessionRunner._execution_service`, `run_knowledge_job`).

**Environment.** `SYSTEM_DEFAULT_LLM_MODEL` and `SYSTEM_DEFAULT_LLM_API_KEY` are applied like `SMTP_*`: `infrastructure/bootstrap.py::apply_system_settings_env_overrides` writes each one that is set into the row **on every startup**, so rotating the variable rotates the stored key, and a value saved on the System Settings screen is overwritten at the next restart while its variable is set. A blank or unset variable leaves its field alone. The two groups (`SMTP_*`, `SYSTEM_DEFAULT_LLM_*`) are validated and applied independently, so a malformed value in one does not hold back the other.

---

### Outgoing email queue

Notification email is delivered asynchronously through the `outbound_emails` table, not inline on the request that produced the notification. Three reasons: a relay that is down for a minute used to lose the message for good, a burst of approval requests used to hit the relay all at once, and a 30-second SMTP timeout used to be charged to a workflow operation.

**The message is rendered at enqueue time.** `to_email`, `subject`, and `body` are frozen from what was true when the notification was produced — who the recipient was, whether their address was verified, what `APP_BASE_URL` said. The worker therefore knows nothing about tenants, users, or notification kinds; it sends what the row says.

**The repository is split in two, and the split is a tenant-isolation decision.** `repositories/outbound_email.py` is the tenant-scoped write and reporting half. `repositories/outbound_email_queue.py` is deliberately tenant-*unscoped* — the third such audited module, alongside `tenant_bootstrap.py` and `effective_roles.py`. A deployment has one relay (`SystemSettings` is platform-scoped), so it has one sender; scoping the drain per tenant would mean N pollers contending for it, which is precisely what the rate limiter exists to prevent.

**One sender at a time.** `services/email_queue_worker.py::EmailQueueWorker.run_forever` holds the `email-queue` advisory lock (`infrastructure/locks.py::email_queue_key`) and waits when another replica has it. Two things fall out of that, and both are why the design is shaped this way: the rate limit can be a plain in-process pause before each send rather than something shared through the database, and the claim can be a plain read-then-update instead of `SELECT ... FOR UPDATE SKIP LOCKED` — so one code path works on both PostgreSQL and SQLite. `lease_expires_at` covers what the lock cannot: a sender that dies mid-batch leaves rows in `sending`, and the next pass reclaims them without spending an attempt.

**One pass** is `run_once`, which is also what the tests drive: reclaim expired leases, resolve the SMTP configuration afresh (an admin may have just fixed it), claim a batch, send it one message at a time through the rate limiter over a single connection, then purge delivered messages past their retention. `run_forever` is that in a loop with a sleep.

**Failure handling.** A failure the relay reports as permanent goes straight to `status=failed`. A transient one is rescheduled by `backoff_delay(attempts, rng=...)` — `min(15s · 2ⁿ, 1h)` times a ±20% jitter, so an outage's backlog does not all land on the relay in the same second when it recovers. The jitter is multiplicative and never reaches zero on purpose: an immediate retry the instant a relay comes back is how you knock it over again. `rng` is a parameter so the delay is reproducible under test. Once `EMAIL_MAX_ATTEMPTS` is spent the message becomes a dead letter with its last error on the row; `sent` rows are purged after `EMAIL_SENT_RETENTION_DAYS`, `failed` rows never.

**Where it runs.** `EMAIL_WORKER_IN_PROCESS` (default true) starts the worker from `main.py`'s lifespan, so a bare `uvicorn main:app` delivers mail. `compose.yml` instead runs `backend/worker.py` as its own service and turns the in-process one off. The worker process deliberately does **not** run migrations — `main.py` owns that, and compose gates the worker on the backend's healthcheck.

`services/metrics.py` exports the backlog as `a2flow_email_queue_depth{tenant,status}` and `a2flow_email_queue_oldest_pending_age_seconds{tenant}`; the depth gauge reports every status including zeros, so a queue that drains does not make its series disappear from the exposition.

---

### Approvals

A human-in-the-loop decision the workflow agent asks for mid-execution. The agent creates a `pending` Approval with the `request_approval` [agent tool](#agent-task-tools) (which also raises the `approval_request` notifications), then calls the client-side `render_approval` tool to show Approve / Reject controls. The frontend writes the decision back via `PATCH /api/v1/approvals/{approval_id}`, which records the requesting user in the audit fields and in `decidedBy`.

A request carries **exactly one destination**, enforced by `request_approval` and mirrored in the database by `ck_approvals_single_destination` (which only forbids naming *both*, so pre-existing destination-less rows stay readable):

- `approver` — one user id. Only that user may resolve it.
- `approverGroupId` — one [user group](#user-groups) id. Any member whose **effective** roles include `approver` may resolve it, and the first decision settles the request. `request_approval` refuses a group with no such member, since nobody could ever resolve it.

`services/approver_groups.py::ApproverGroupResolver` is the single place that answers "which groups does this caller count as an approver for", and it applies the role gate. Every consumer — `ApprovalService.resolve` / `.list`, `WorkflowExecutionAccessPolicy`, and `WorkflowTaskService`'s status guard — goes through it, so a plain member of an approver group gains nothing from the membership. It reads **effective** roles, like every other non-`super_admin` role check.

Each approval stores `workflowExecutionId` (FK, `ON DELETE CASCADE`), an optional `workflowTaskId` (FK, `ON DELETE SET NULL`) marking where the approval takes effect rather than the single task it authorizes — see [MCP tool certificates](#mcp-tool-certificates) — one of `approver` / `approverGroupId` (both FKs, `ON DELETE RESTRICT` — a destination that could vanish would strand the request), a `title`, optional `description`, a `status` (`pending` / `approved` / `rejected` / `returned`), an optional `response` comment, and the server-managed `decidedAt` / `decidedBy`. The latter two are declared on the table class only, so no client payload can write them; both are stamped once, on the write that first leaves `pending`. `decidedBy` is what identifies the actual decider for a group destination. Because `approverGroupId` restricts, deleting a group an approval is still addressed to returns `409 CONFLICT_REFERENCED`.

`approvedCalls` is what the decision is *about*, and the argument-level counterpart to the certificate's frozen tool set: a list of `{mcpServerId, toolName, arguments, unconstrainedArguments}` entries, where each argument name maps to a constraint carrying exactly one of `eq` / `in` / `lte` / `gte` / `matches` plus an optional `optional` modifier. `unconstrainedArguments` marks a tool the workflow's design exempted from input approval (`ToolBinding.requiresInputApproval`, set on a task template and copied onto the run's tasks): it permits any arguments, carries no `arguments` of its own, and is written **only** by `request_approval` — an agent-supplied entry setting it is refused, so a run cannot exempt itself. It is declared on `ApprovalCreate` but **redeclared on the table class** as `list[dict[str, Any]]` over a `JSONColumn` — SQLAlchemy's JSON serializer cannot encode a Pydantic model, the same reason `MCPToolMock.responses` is declared that way — and `ApprovalRead` restores the typed shape for `GET /api/v1/approvals/{id}` so the generated frontend bindings describe it. The list endpoint deliberately keeps the table class: a declaration is detail, and nothing filters or sorts on it.

Because the field is absent from `ApprovalUpdate` and there is no `POST /approvals`, it is unwritable through the API by construction — the same technique `decidedAt` / `decidedBy` use — so `request_approval` is its only writer. Shape validation therefore lives in `infrastructure/approved_calls.py::validate_declaration`, called from `request_approval`, and **not** in a model validator: `Approval` inherits `ApprovalCreate`'s validators and FastAPI runs them on the way *out* too, so a rule rejecting a legacy shape would turn an old row from readable into an HTTP 500. `request_approval` also requires the declaration to name **exactly** the tools bound to the tasks the prospective approval would cover **that require input approval** — computed by `_prospective_tool_bindings`, which runs `covered_task_ids` over an `active_approval_by_task` mapping with the named task pointed at a placeholder, so the not-yet-written request takes the task over exactly as the real row will. It returns the covered pairs split in two: a pair counts as exempt only when *every* covered binding of it clears `requiresInputApproval`, so the stricter step decides where two disagree. The exempt pairs must be left out of the request, and `request_approval` appends an `unconstrainedArguments` entry for each before writing the row — which is what keeps the stored declaration the complete list of what the decision authorizes, for the approver reading it and for the gate matching against it. An empty declaration is accepted only when no covered task binds anything requiring input approval. Both checks run **before** the tool-mock short-circuit: a mock skips the side effects, not the validation.

A decision is final: a `PATCH` that would *change* an already-recorded `status` returns `409 APPROVAL_ALREADY_RESOLVED` rather than overwriting it, which is what keeps two racing members of one approver group from clobbering each other. Editing only the `response` comment afterwards is still allowed and moves neither stamp.

`GET /api/v1/approvals` (list, with the shared pagination / sort / filter query params) is scoped like the workflow-executions list: a super admin sees every approval in the tenant, everyone else sees only approvals addressed to them — directly, or through a group they may approve for — or belonging to a WorkflowExecution they initiated. `GET` / `PATCH /api/v1/approvals/{id}` remain unscoped by id. All three are in the [API reference](http://localhost:3000/api-doc). Fetching a missing approval returns `404 NOT_FOUND`.

Both endpoints — list (ordered `created_at` DESC, `?unreadOnly=true` for the bell's unread badge) and mark-read — are in the [API reference](http://localhost:3000/api-doc). Reading or marking another user's notification returns `404 NOT_FOUND`.

---

### Agent streaming — `POST /api/v1/agent`

This endpoint and the design-session variant `POST /api/v1/workflows/{id}/agent` are marked `include_in_schema=False`, so they are **not** in the [API reference](http://localhost:3000/api-doc) and are documented here instead.

Send an [AG-UI `RunAgentInput`](https://docs.ag-ui.com/concepts/events) to a session and receive the agent's response as an SSE stream. If no ADK session exists for the provided `threadId`, one is created implicitly.

**Request body** (AG-UI standard format, camelCase)

| Field | Type | Required | Description |
|---|---|---|---|
| `threadId` | string | Yes | Session ID (a UUID generated by the client; sessions are created lazily on first use) |
| `messages` | array | Yes | Message list; the last `role: "user"` entry is used as the prompt |
| `runId` | string | No | Run ID (auto-generated UUID if omitted) |
| `tools` | array | No | Tool definitions (currently unused) |
| `context` | array | No | Context items (currently unused) |
| `state` | any | No | Agent state (currently unused) |

The caller's identity is resolved from the authenticated session cookie (same convention as the REST endpoints). As a `POST`, this endpoint also requires the `X-CSRF-Token` header.

Reusing the same `threadId` preserves conversation history.

Only one run of a given session may be in flight at a time. A request for a `threadId` that is already streaming — including from another backend replica — is refused with HTTP 409 `SESSION_RUN_IN_PROGRESS` before any SSE headers are sent, so the caller gets a normal JSON error envelope rather than a broken stream. See [Horizontal scaling](#horizontal-scaling).

**SSE response (AG-UI event sequence)**

Text response:

```
data: {"type":"RUN_STARTED","threadId":"<threadId>","runId":"<runId>"}

data: {"type":"TEXT_MESSAGE_START","messageId":"<id>","role":"assistant"}

data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"<id>","delta":"chunk of response text"}

data: {"type":"TEXT_MESSAGE_END","messageId":"<id>"}

data: {"type":"RUN_FINISHED","threadId":"<threadId>","runId":"<runId>"}
```

A2UI response (when the agent calls `send_a2ui_json_to_client`):

```
data: {"type":"RUN_STARTED","threadId":"<threadId>","runId":"<runId>"}

data: {"type":"TOOL_CALL_START","toolCallId":"<id>","toolName":"send_a2ui_json_to_client"}

data: {"type":"TOOL_CALL_ARGS","toolCallId":"<id>","delta":"...A2UI JSON..."}

data: {"type":"TOOL_CALL_END","toolCallId":"<id>"}

data: {"type":"RUN_FINISHED","threadId":"<threadId>","runId":"<runId>"}
```

On error:

```
data: {"type":"RUN_ERROR","message":"error description"}
```

**curl example**

```bash
# Generate a thread/session ID once and reuse it on subsequent requests to keep the conversation in the same session.
SESSION=$(python -c 'import uuid; print(uuid.uuid4())')

curl -N -X POST http://localhost:8000/api/v1/agent \
  -H "Content-Type: application/json" \
  -b cookies.txt -H "X-CSRF-Token: $CSRF" \
  -d "{\"threadId\": \"$SESSION\", \"runId\": \"$(python -c 'import uuid; print(uuid.uuid4())')\", \"state\": {}, \"tools\": [], \"context\": [], \"messages\": [{\"id\": \"m1\", \"role\": \"user\", \"content\": \"What is Python?\"}], \"forwardedProps\": {}}"
```

---

### `GET /api/v1/health`

Health check — checks database connectivity (`SELECT 1`) and returns `200
{"status": "ok"}` or `503 {"status": "unavailable"}`, outside the response
envelope. Used for both liveness and readiness gating (e.g. a Kubernetes
probe, or `compose.yml`'s `backend` service `healthcheck:`). Polled
frequently, so it's excluded from the uvicorn access log (see
`infrastructure/logging_context.py`).

```bash
curl -i http://localhost:8000/api/v1/health
# 200 {"status": "ok"}
```
