# Contributing to A2Flow

Work on a branch, and let the git hooks run the checks: `lefthook` runs the linters,
formatters, type checkers, and both test suites before a commit lands, and `next build`
plus the manual site's build before a push. A change is done when those pass **and** its documentation is updated in
the same commit — a new symbol carries its doc comment, a user-visible feature carries
its manual page in every locale, a new build step carries its line in this file. The
conventions are collected in [CLAUDE.md](CLAUDE.md).

All documentation — docs, comments, commit messages — is written in English. The one
exception is `website/i18n/`, which holds the manual's translations.

## Repository layout

```
a2flow/
├── backend/   # FastAPI + Google ADK agent
├── frontend/  # Next.js 16 chat UI
├── website/   # The manual site (Docusaurus → GitHub Pages)
├── video/     # The promo video (Remotion)
└── e2e/       # Browser end-to-end tests (e2e → GitHub Actions)
```

## Setting up

### 0. Toolchain ([mise](https://mise.jdx.dev/))

Python, Node.js, pnpm, uv, and lefthook versions are pinned in [mise.toml](mise.toml)
and provisioned by mise, so every machine runs the same toolchain. Install mise once:

| OS | Command |
|---|---|
| Windows | `winget install jdx.mise` |
| macOS | `brew install mise` |
| Linux | See the [installation docs](https://mise.jdx.dev/installing-mise.html) |

Activate it in your shell (see [activation docs](https://mise.jdx.dev/installing-mise.html#shells)
for bash/zsh/fish; on Windows add `(&mise activate pwsh) | Out-String | Invoke-Expression`
to your PowerShell `$PROFILE`), then install the tools from the repository root:

```bash
mise trust
mise install
```

On Windows, also put mise's shims directory (`%LOCALAPPDATA%\mise\shims`) on your
`PATH`. Git hooks and editor integrations are spawned outside an activated shell and
resolve `uv` / `pnpm` / `python` from `PATH` alone.

Not using mise? The minimum versions are Python 3.11+, Node.js 20+, plus
[uv](https://docs.astral.sh/uv/), pnpm, and lefthook installed by hand.

### 1. Backend

```bash
cd backend
uv sync
cp .env.example .env
# Edit .env — set SYSTEM_DEFAULT_LLM_MODEL and SYSTEM_DEFAULT_LLM_API_KEY
uv run uvicorn main:app --reload
```

The API is now available at `http://localhost:8000`. See
[LLM configuration](https://kaitoy.github.io/a2flow/docs/getting-started/llm-configuration)
for the model and API-key settings.

### 2. Frontend

```bash
cd frontend
pnpm install
# Optional: cp .env.local.example .env.local  (only needed if backend is not on :8000)
pnpm dev
```

Open [http://localhost:3000](http://localhost:3000).

### 3. Git hooks (lefthook)

Pre-commit / pre-push hooks run linters, formatters, type checkers, and tests.
`mise install` already provides the `lefthook` binary; run `lefthook install` once from
the repository root to wire it into `.git/hooks/`. See
[.claude/rules/git-workflow.md](.claude/rules/git-workflow.md) for what each hook runs.

### Or: Docker Compose

The whole stack — PostgreSQL 18, the backend, the outgoing-email worker, the MCP proxy,
and the frontend — comes up with [compose.yml](compose.yml):

```bash
echo SYSTEM_DEFAULT_LLM_API_KEY=your_google_api_key_here > .env
docker compose up --build
```

`backend/Dockerfile` builds two images from one source tree, selected by `target:`.
`backend` (used by the `backend` and `worker` services) serves the API; `mcp-proxy` adds
Node.js and is the only image that launches a registered MCP server. That is also why
the backend image no longer carries Node.js: it stopped launching them.

Running a local `uvicorn main:app` instead reaches MCP servers from the backend process,
as it always did — the proxy is selected by `MCP_PROXY_URL`, which only `compose.yml`
sets.

See [Run with Docker Compose](https://kaitoy.github.io/a2flow/docs/getting-started/docker-compose)
for the details.

## Toolchain versions

[mise.toml](mise.toml) is the single source of truth for the Python, Node.js, pnpm, uv,
and lefthook versions. Run `mise install` after cloning or after any change to it.

Bumping a version there means updating the places that pin the same tool independently,
in the same change:

| `mise.toml` entry | Also update |
|---|---|
| `python` | `backend/.python-version`, `backend/Dockerfile` and `frontend/Dockerfile` base image tags |
| `node` | `backend/Dockerfile` (its `mcp-proxy` stage, the only one that needs Node.js) and `frontend/Dockerfile` base image tags |
| `pnpm` | `packageManager` in `frontend/package.json`, `website/package.json`, `video/package.json`, and `e2e/package.json` (the frontend Docker build installs that version, and pnpm self-switches to it), plus the four `pnpm-lock.yaml` files: run `pnpm install` in each of those directories, since the lockfile records pnpm's own version and `pnpm install --frozen-lockfile` (Docker build, CI) fails until it matches |

`backend/pyproject.toml` sets `[tool.uv] python-preference = "only-system"` so `uv sync`
builds `backend/.venv` from the mise-pinned interpreter on `PATH` instead of downloading
its own. `requires-python`, ruff's `target-version`, and mypy's `python_version` stay at
the 3.11 support floor and are deliberately not bumped alongside `mise.toml`.

## Testing

```bash
cd backend && uv run pytest       # parallel via pytest-xdist; no API keys needed
cd frontend && pnpm test          # vitest + Testing Library + MSW on happy-dom
```

Both suites also run from the pre-commit hook, gated so a backend-only or frontend-only
commit skips the other side. See [backend/README.md](backend/README.md#testing) and
[frontend/README.md](frontend/README.md#testing) for the options each takes.

Prefer a property-based test to an example-based one wherever a rule covers every input:
[CLAUDE.md](CLAUDE.md#property-based-tests-first) has the policy, and
[backend/README.md](backend/README.md#property-based-tests) (Hypothesis) and
[frontend/README.md](frontend/README.md#property-based-tests) (fast-check) the how-to.

`backend/infrastructure/client_contract.json` — the client tools and A2UI context the
backend attaches to the turns it runs itself — is generated from the frontend, and
`frontend/src/lib/clientContract.test.ts` fails when the two drift apart. After changing
the A2UI middleware config, the catalog, or `render_approval`, regenerate and commit it:

```bash
cd frontend && UPDATE_CLIENT_CONTRACT=1 pnpm vitest run src/lib/clientContract.test.ts
```

### End-to-end tests

[e2e/](e2e/) drives the real app in Chromium with [e2e](https://e2e.com/), a test
runner built on Playwright. Its main job is to check that the app does what the
[manual](website/docs/) says: each test file's doc comment names the manual pages it
checks, so a change to one of those pages comes with a change to its test.

| Test | Flow |
|---|---|
| `tests/tags.e2e.ts` | An admin creates, edits, and deletes a tag |
| `tests/users-groups.e2e.ts` | The Super Admin role (offered to a Super Admin only, exclusive), roles from groups, a disabled account's badge, a password reset by an admin, verifying an address through the mailed link, deleting a user who owns records, and user groups (no Super Admin grant, Admin-only writes, roles applied on the next request) |
| `tests/registries.e2e.ts` | Secrets (values never returned, Vault secrets Admin-only, missing references refused), MCP servers (save-time script checks, `${env:NAME}`, Test Run, Fetch tools), agent skills (no password over `http://`, no Generate without a revision), and knowledge-base source rules |
| `tests/access-tags.e2e.ts` | The tag record's rules, who writes plain and access-control tags, who sees a record carrying access-control tags, the attach guard rail, and renaming and deleting |
| `tests/account.e2e.ts` | Sign-in lockout, two-factor authentication (personal, tenant-required, and skipped on a remembered device), the forced first password change, the Password card's rules, the language preference, sign-up through the mailed link, and the privacy policy link |
| `tests/personal-access-tokens.e2e.ts` | A service account that cannot sign in, its token reading within its scopes, refused outside them and once revoked, a token never exceeding its user's roles, and members issuing their own from Profile once the tenant allows it |
| `tests/tenants-impersonation.e2e.ts` | Tenant records (kebab-case name, unique display name, no deleting a tenant with users, disabling one), the tenant switcher and All tenants, who may impersonate whom, the impersonation audit trail, and System Settings (Super Admin only, Vault address, test email, tenant limit) |
| `tests/roles-navigation.e2e.ts` | Which sidebar entries and welcome cards each role sees, access-denied create forms and Audit Logs, and read-only detail pages without the write role |
| `tests/workflows.e2e.ts` | A workflow generated, published by a Reviewer, run by a Requester, approved by a user group (whose member may then read the run but not drive it) and completed (with notifications and the audit trail); `modified` and Discard changes, version history and restore, deactivating, a run asking a group for input, answered or declined by a member with no role, a failed generation, task-template rules, a bound server's deletion, and a draft run with mocks |
| `tests/dashboard-audit-notifications.e2e.ts` | The Dashboard's tiles, panels and remembered look; Audit Logs refusing non-Admins; a notification in the bell, on the Notifications page and in the mailbox, its row in Audit Logs → Emails, and who may delete that row |
| `tests/demo-data.e2e.ts` | Loading the demo data in a throwaway tenant, the records it registers, a demo developer seeing only their provider's skill, loading again restoring a deleted record, and clearing it from one tenant only |
| `tests/aws-walkthrough.e2e.ts` | The manual's AWS walkthrough on its tool-mock path: load the demo data from Admin Settings, impersonate `demo-aws-developer`, generate a workflow from the demo skill, run the draft with the seeded mocks, and see it complete |

Tests put the data they need in place through the REST API and check the behaviour in
the browser. [e2e/tests/support/](e2e/tests/support/) holds the helpers:

| File | What it gives a test |
|---|---|
| `api.ts` | `Api`, a signed-in REST client (`Api.admin()`, `Api.root()`, `Api.login(...)`) whose `signIn(browser)` hands its session to the browser; `uniq()` for unique names |
| `seed.ts` | `createUser` (past its forced first password change), `createGroup`, `createTag`, `createTenant` (a throwaway tenant with its own Admin), `createEchoServer` (a stdlib-only Python script MCP server) |
| `login.ts` | Signing in through the sign-in screen |
| `list.ts` | `filterList`, which filters a list by one column so the row a test looks for is on the first page, and `row`, the row with a given text |
| `toast.ts` | `toast`, the toast with a given text |
| `mail.ts` | `waitForMail` and `linkIn`, reading what the SMTP sink received |
| `totp.ts` | The current authenticator code for a key the sign-in screen shows |

The tests share one database and run in parallel (and a CI retry reruns against the
same state), so every name a test creates goes through `uniq()`. A test that changes a
setting of a whole tenant — lockout, required two-factor authentication, the tenant's
LLM, demo data — does it in a tenant from `createTenant()`, never in Default.
Lists show 20 rows a page and the shared database keeps growing, so a test filters a
list with `filterList()` before picking a row by its text.

[e2e.yml](.github/workflows/e2e.yml) runs it on every push and pull request that
touches `backend/`, `frontend/`, or `e2e/`; a failed run uploads the traces,
screenshots, and app log as the `e2e-results` artifact. It is not in the git hooks.

No LLM API key is involved. [e2e/start.sh](e2e/start.sh) — which the runner launches —
starts the backend through [backend/scripts/e2e_server.py](backend/scripts/e2e_server.py)
with `SYSTEM_DEFAULT_LLM_MODEL=e2e-fake`. That script registers a scripted model with ADK's model
registry, so every agent and the summarizer get the same tool calls on every run:
the design agent registers two task templates — one that asks for approval, one that
calls an MCP tool — and the execution agent works both tasks through to `completed`,
pausing on `render_approval` while a real approval is pending. By default it plays the
demo AWS launch; a `[e2e:{"server": …, "approvers": …}]` marker in the generation
prompt switches it to a script server's `echo` tool and a user group of approvers
(`scenario()` in [e2e/tests/support/workflow.ts](e2e/tests/support/workflow.ts) builds
it, optionally with an `"ask"` group the run asks for input first, and `createCast()` there sets up the users, server, group and skill). No
production code knows about it. Change the script when a flow under test needs
different agent behaviour. It also keeps `backend/.env` out of the run, so a
developer's run sees only what `start.sh` sets, like CI's.

The demo skill is still cloned from GitHub once the test loads the demo data, so the suite needs network
access. Both servers bind `127.0.0.1` (backend on 8099, frontend on 3099) against a
throwaway database that `start.sh` deletes on exit. `start.sh` also sets `ROOT_PASSWORD`,
turns sign-up on, and points the SMTP settings at
[backend/scripts/e2e_smtp_sink.py](backend/scripts/e2e_smtp_sink.py), a stdlib SMTP
server on 127.0.0.1:2525 that saves every message under `e2e/.e2e/mail/`.

e2e itself documents Linux, macOS, and WSL. It also runs from Git Bash on native
Windows, with one catch: when the run ends, the servers `start.sh` launched keep
running, because stopping Git Bash does not stop its children. Stop the
`scripts.e2e_server`, `scripts.e2e_smtp_sink`, and `next start` processes by hand
before the next run (or keep them for the next run, which reuses them, as long as
neither the backend nor `start.sh` changed).

```bash
cd frontend && pnpm build                          # start.sh serves this build
cd ../e2e && pnpm install
pnpm exec e2e-web install chromium --with-deps     # once
pnpm exec e2e run
```

Tests find elements by `data-testid` only — never by visible text, role names, or CSS
classes — so a wording, translation, or styling change cannot break them.
[frontend/README.md](frontend/README.md#test-ids) has the naming convention.

### Running the backend suite against PostgreSQL

The backend suite runs on in-memory SQLite by default — no setup, nothing to
install. A deployment runs on PostgreSQL, though, and the two disagree on more
than syntax: native enum types, collation-driven sort order, `jsonb` versus
`JSON`, and a transaction that stays aborted after a failed statement. Setting
`A2FLOW_TEST_PG_URL` to a reachable server points **the whole suite** at it
instead. [compose.test.yml](compose.test.yml) brings up a throwaway server for
exactly that:

```bash
docker compose -f compose.test.yml up -d          # PostgreSQL 18 on port 5433
cd backend && A2FLOW_TEST_PG_URL=postgresql+asyncpg://a2flow:a2flow@localhost:5433/a2flow_test uv run pytest
docker compose -f compose.test.yml down
```

That server keeps nothing on disk and is separate from `compose.yml`'s `db`
service, which owns a developer's real application data — a test run empties
every table it can reach, so never aim the variable at a database you care
about. Within the server, each pytest process takes a schema of its own
(`backend/tests/_engine.py`), created once and dropped at the end, so
`pytest-xdist` workers stay isolated and an existing database's tables are never
touched.

[backend-tests.yml](.github/workflows/backend-tests.yml) runs both backends on
every push and pull request that touches `backend/`, so a dialect-specific break
is caught there even though the pre-commit hook only runs the SQLite half.

Two modules do their own thing regardless of that variable, because they exist
to compare the dialects rather than to run on one:
`tests/test_workflow_published_version_repo.py` (the only query that reads
*into* a JSON column, spelled `jsonb_array_elements` on PostgreSQL and
`json_each` on SQLite) and `tests/test_migrations.py` (`alembic upgrade head`
must produce the declared schema on both). Each names both dialects explicitly
and skips its PostgreSQL half when the variable is unset.

## API contract (OpenAPI → Zod)

The REST endpoints are described by the FastAPI app and exported as OpenAPI 3.1. The
frontend consumes that spec to generate Zod schemas and TypeScript types, which are then
used for runtime response validation.

```
backend/main.py (FastAPI app)
   │
   │  uv run python -m scripts.export_openapi
   ▼
backend/openapi.yaml ◄─── gitignored (regenerated locally / in CI)
   │
   │  pnpm generate:api  (frontend)
   ▼
frontend/src/generated/api/{types,zod,sdk,client}.gen.ts  ◄─── gitignored
```

The AG-UI streaming endpoint (`POST /agent`) is marked `include_in_schema=False` and is
intentionally excluded from the spec — its events are typed by `@ag-ui/core`. The
`{meta, data, error}` response envelope is built by the routes themselves (each declares
`response_model=ApiResponse[T]` and returns `ApiResponse(meta=…, data=…)`) and by the
exception handlers for errors, so its shape **is** part of the spec. The generated SDK
(`sdk.gen.ts`, one function per operation over the bundled fetch client in
`client.gen.ts`) validates each response against its generated Zod schema, and the
frontend's internal `unwrap()` helper in `lib/api.ts` returns the inner `data` (throwing
`ApiClientError` if the envelope carries an error body or the status is not 2xx).

`pnpm generate:api` (frontend) runs the backend export step via `uv` first, then the
codegen — so a single command keeps both layers in sync. The frontend's `predev` and
`prebuild` hooks invoke it automatically, so `pnpm dev` and `pnpm build` regenerate the
spec and schemas on every run. `uv` must be available on `PATH`.

Regenerating can rename the SDK exports in `sdk.gen.ts`, since they embed the full URL
path segments — adding an `/api/v1/` prefix turns `listAgentSkillsAgentSkillsGet` into
`listAgentSkillsApiV1AgentSkillsGet`. After any regeneration,
`cd frontend && pnpm build` is the quick check: a type error on an `sdk.` call in
`lib/api.ts` is a name mismatch to fix.

The frontend is on TypeScript 7, which ships no classic compiler API. Two tools still
need one, so each gets a workaround:

| Tool | Workaround |
|---|---|
| `openapi-ts` (imports `typescript` at runtime) | [frontend/.pnpmfile.cjs](frontend/.pnpmfile.cjs) replaces its `typescript` peer with `@typescript/typescript6`, the TypeScript 6 API package |
| `next build` type check | `experimental.useTypeScriptCli` in `frontend/next.config.ts` runs the `tsc` CLI instead of the API |

Drop each one once its tool supports TypeScript 7 directly.

The same `.pnpmfile.cjs` keeps `@a2ui/react` on Zod 3: its types have to share the
Zod that `@a2ui/web_core` bundles, while the rest of the frontend is on Zod 4.

Every collection endpoint accepts a shared set of `limit` / `offset` / sort (`s`) /
filter (`q`) query parameters, with camelCase field names. See
[.claude/rules/api-conventions.md](.claude/rules/api-conventions.md) for the full
reference.

### Interactive API reference

An interactive [Scalar](https://scalar.com/) reference is served at
[http://localhost:3000/api-doc](http://localhost:3000/api-doc). It loads the FastAPI
app's live OpenAPI document (`/openapi.json`, proxied to the backend by
`src/proxy.ts`), so it always reflects the running backend. Only admins and super
admins can open the page.

Scalar's browser bundle is served from this origin, not a CDN:
`scripts/copy-scalar-bundle.mjs` copies it from the exact-pinned
`@scalar/api-reference` dev dependency into `public/scalar/` (gitignored) on every
`predev` / `prebuild`, and the frontend Dockerfile runs the same script. To upgrade
Scalar, bump that dependency.

## The manual site

```bash
cd website
pnpm install
pnpm start                 # dev server on http://localhost:3100/a2flow/ (English)
pnpm start --locale ja     # dev server in another locale: ja, es, zh-CN, ko, fr (one at a time)
pnpm build                 # builds every locale; fails on broken links
pnpm serve                 # serves the build — the only way to exercise search
python scripts/check-translations.py  # every translation still has the English page's shape
```

The manual comes in the GUI's six languages. Every page has an English original under
`website/docs/` and a translation under
`website/i18n/<locale>/docusaurus-plugin-content-docs/current/` for each of `ja`, `es`,
`zh-CN`, `ko` and `fr`; **all are updated in the same change**. Docusaurus silently falls
back to English for a missing page and only warns about a broken anchor, so the build
does not catch a translation that is absent or has drifted. `check-translations.py` does:
it compares headings and their ids, code fences, table rows, front matter, links, images,
and bold that would not render. What belongs on the site and what stays in this repository
is described in [website/README.md](website/README.md).

### Diagrams

The manual's diagrams are [diagram-design](https://github.com/cathrynlavery/diagram-design)
renders, not Mermaid. Each has an editable HTML source under
`website/diagram-sources/<section>/` (light and `-dark` variants) and an exported
light/dark SVG pair next to the page under `img/`, referenced with a `#gh-light-mode-only`
/ `#gh-dark-mode-only` fragment that `website/src/css/custom.css` toggles on.

The translated diagrams are **derived, not drawn**: `website/diagram-sources/<locale>/` and
the SVGs under `website/i18n/<locale>/…/img/` are rebuilt from the English sources by

```bash
python website/scripts/diagrams/render.py                                  # every locale
python website/scripts/diagrams/render.py --locale es                      # one locale
python website/scripts/diagrams/render.py --locale es guides/secrets-usage # one diagram
```

which applies the label translations in `website/scripts/diagrams/specs/<locale>.py`,
recolours the result into the dark variant, and exports both SVGs. After changing an English
diagram, update its entry in each spec (the script fails if a translated string no longer
matches) and rerun it; never hand-edit the generated files.

## Demo assets

The demo `AWS EC2 Pricing` knowledge base is seeded with
`backend/infrastructure/demo_assets/ec2-on-demand-pricing.pdf`. To change its figures, edit
`backend/scripts/build_demo_pricing_pdf.py`, run `cd backend && uv run scripts/build_demo_pricing_pdf.py`
(its inline metadata pulls in `fpdf2`, which is not a backend dependency), and commit the
regenerated PDF.

The 30-second promo video for X lives in [video/](video/), a Remotion project that animates
screenshots of the running app. [video/README.md](video/README.md) covers rendering it and
recapturing its screenshots.

## Further reading

- [backend/README.md](backend/README.md) — API reference, implementation notes, environment variables
- [frontend/README.md](frontend/README.md) — project structure, component overview, environment variables
- [docs/a2ui-flow.md](docs/a2ui-flow.md) — how A2UI surfaces are generated and rendered, end to end
- [DESIGN.md](DESIGN.md) — the design system: colors, typography, spacing, component styles
