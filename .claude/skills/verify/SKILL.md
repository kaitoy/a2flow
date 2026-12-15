---
name: verify
description: Launch a2flow (backend + frontend) against throwaway state and drive it end to end. Use when confirming a change works in the real app rather than only in tests.
---

# Verifying a2flow by running it

Run the backend and frontend against a scratch database and skill store, never
the developer's `backend/a2flow.db` — it predates Alembic and has no
`alembic_version` stamp, so `alembic upgrade head` fails on it with
`table users already exists`.

## Launch

```powershell
$sp = "<scratchpad>"
New-Item -ItemType Directory -Force "$sp\st\sk" | Out-Null
$env:DB_URL = "sqlite:///$sp/st/v.db"
$env:SKILLS_DIR = "$sp\st\sk"
$env:ADMIN_PASSWORD = "verify-pass-123"
$env:SECRET_KEY_FILE = "$sp\st\k.key"
cd backend
uv run uvicorn main:app --host 127.0.0.1 --port 8099
```

Keep `SKILLS_DIR` **short**. A skill clone writes
`<skill_id>/.tmp-xxxxxxxx/.git/objects/pack/pack-<40 hex>.pack` beneath it, and
a deep root pushes that past Windows' 260-char `MAX_PATH`; dulwich then fails
with `WinError 3` mid-clone.

The scratchpad path is itself deep, so `"$sp\st\sk"` above only survives a
shallow clone target like `octocat/Hello-World`. Loading the demo data
(`POST /api/v1/demo-data` as `admin`, or **Load demo data** on Admin Settings)
clones **this** repository, whose own paths run to
`frontend/src/app/(admin)/workflows/[workflowId]/task-templates/[templateId]/page.test.tsx`,
and that overflows — the clone dies with `FileNotFoundError` (not `WinError 3`)
and the demo skill lands in `syncStatus: failed`. Everything else in the demo
dataset still loads, so ignore it unless you need the skill.

Since any agent-running verification needs a repo with a `SKILL.md` (see
"Picking the skill repository" below), and the one to hand is this repository,
just default to `$env:SKILLS_DIR = "C:\a2f\sk"` — it clones a2flow without
overflowing.

Wait for the backend with `GET http://127.0.0.1:8099/api/v1/health`, not
`/health` — the health router declares `/health` but is mounted under
`api_router`'s `/api/v1` prefix like every other route, so the bare path answers
404 forever and reads as "still starting".

Frontend (only needed for UI work). Serve a production build, not `next dev`:
Next allows one dev server per project, and the developer's own `next dev` on
port 3000 is usually already running from the same `frontend/` directory.

```powershell
cd frontend
$env:BACKEND_BASE_URL = "http://127.0.0.1:8099"
pnpm build
pnpm exec next start --port 3099
```

`BACKEND_BASE_URL` is read at runtime by `src/proxy.ts`. The "next start does not
work with output: standalone" warning is harmless here.

Open the UI at **`http://127.0.0.1:3099`**, not `localhost`. Cookies ignore the
port, so logging in on `localhost:3099` overwrites the `a2flow_session` cookie of
the developer's `localhost:3000` tab; that tab's next poll gets a 401 from its own
backend, and the 401 handler deletes the cookie for both — the verify tab then
bounces to `/login` a minute or two later with nothing in the 8099 log. (The
opposite advice — `localhost` only — applies to `next dev`, whose dev resources
refuse cross-origin access from `127.0.0.1`.)

## Drive the API

Auth is a session cookie plus a CSRF header echoing the `a2flow_csrf` cookie:

```bash
LOGIN=$(curl -s -c /tmp/cj.txt -X POST http://127.0.0.1:8099/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"verify-pass-123","tenantName":"default"}')
CSRF=$(grep a2flow_csrf /tmp/cj.txt | awk '{print $7}')
ADMIN_ID=$(echo "$LOGIN" | python -c "import json,sys; print(json.load(sys.stdin)['data']['id'])")

# AgentSkill is tenant-scoped and gated behind `developer`; the seeded admin
# only holds `admin` by default. Grant itself `developer` too (self-granting
# a non-super_admin role is allowed — UserService.update only gates
# super_admin grant/revoke).
curl -s -b /tmp/cj.txt -H "X-CSRF-Token: $CSRF" -X PATCH \
  http://127.0.0.1:8099/api/v1/users/$ADMIN_ID \
  -H 'Content-Type: application/json' \
  -d '{"roles":["admin","developer"]}'

curl -s -b /tmp/cj.txt -H "X-CSRF-Token: $CSRF" -X POST \
  http://127.0.0.1:8099/api/v1/agent-skills \
  -H 'Content-Type: application/json' \
  -d '{"name":"s","repoUrl":"https://github.com/octocat/Hello-World","repoPath":""}'
```

`tenantName` is **required** for `admin`, and omitting it is the one failure
that looks like a wrong password: a tenant-scoped username is unique only
within its tenant, so `AuthService.login` cannot resolve it without the tenant
and answers the same generic `401 UNAUTHENTICATED` / "Invalid username or
password" it gives for a bad password. `default` is the seeded tenant's name
(the kebab-case identifier, not the `Default` display name). Omit `tenantName`
only for a platform-scoped user such as `root`.

`admin` (`ADMIN_PASSWORD`) is the seeded Default-tenant account — it's the
right login for any tenant-scoped route like the one above. Don't switch this
to `root`/`ROOT_PASSWORD`: `root` holds `super_admin` and is therefore
platform-scoped (`tenant_id` is always `null` for a super_admin, by DB
constraint), so it can never pass a tenant-scoped route's authorization check
at all. Only reach for `root` to verify something genuinely platform-wide,
e.g. the Tenants admin page.

Registering a skill clones **in the background**, so poll
`GET /api/v1/agent-skills/{id}` until `syncStatus` leaves `pending`. A clone
takes ~4s.

### Picking the skill repository

Which repo you register depends on how far you need to get:

- **Registration / clone plumbing only** — `https://github.com/octocat/Hello-World`
  with `repoPath: ""`. Tiny, public, stable HEAD
  (`7fd1a60b01f91b314f59955a4e4d4e80d8edf11d`), and shallow enough to clone under
  a scratchpad-deep `SKILLS_DIR`. It reaches `syncStatus: ready`.
- **Anything that actually runs an agent** — Hello-World is useless: it has no
  `SKILL.md`. The skill still clones fine, but the first thing that resolves an
  agent fails. Workflow generation, for instance, lands in
  `status: "failed"` with `generationError: The design run failed
  unexpectedly. Check the server log for details.` — `generationError` carries
  a fixed summary, never the raw reason, so the actual cause (`SKILL.md not
  found in '<skills_dir>/<skill_id>/<sha>'`, which reads like a clone problem
  and is not one) is only in the backend log.

  Use this repository's own sample skill instead:

  ```json
  {"name":"s","repoUrl":"https://github.com/kaitoy/a2flow",
   "repoPath":"sample_skills/aws-ec2-launch"}
  ```

  `repoPath` is the subdirectory holding `SKILL.md`, so a monorepo works as long
  as it points at the skill folder. This is the same skill the demo dataset
  registers. It clones fine **only with a short `SKILLS_DIR`** such as
  `C:\a2f\sk` (see the `MAX_PATH` note under Launch) — verified working there.

### Generating a workflow

`POST /api/v1/agent-skills/{id}/workflows` (`{"name":…,"prompt":…}`) creates the
workflow in `status: "generating"` and runs the initial design agent in the
**background**, so poll `GET /api/v1/workflows/{id}` until the status leaves
`generating` (`draft` on success, `failed` with `generationError` otherwise).
This calls the real LLM configured in `backend/.env` and takes ~30-60s. The
resulting task templates are on `GET /api/v1/workflows/{id}/task-templates`.

### Running a workflow (the workflow session)

`POST /api/v1/workflows/{id}/execute` only accepts a `published` or `modified`
workflow, so a freshly generated `draft` needs `POST
/api/v1/workflows/{id}/publish` first — otherwise it answers `409
WORKFLOW_NOT_RUNNABLE`. The execution comes back with its own id; its chat lives
at `/workflow-executions/{executionId}/session` in the UI. The server starts the
run itself the moment it is created -- no page has to be open -- so watch
`GET /api/v1/workflow-executions/{id}/sessions` for the main session's `status`
(`queued` → `running` → `waiting_for_input` / `waiting_for_approval` / `idle`).
Opening the page right after executing shows the kickoff turn arrive live over
`.../sessions/{sid}/stream`; opening it later shows it from the history.
`admin` holds no `approver` role, so a run that asks for approval needs a user
or group that does before the approval path can be driven. With the demo data
loaded, the demo tool mocks stub the side-effecting calls, so the run plays through
without reaching AWS.

### Driving the design chat

The design chat runs on the server like a workflow session: the browser never
runs the agent, so neither do you. Its session is addressed by the workflow
id, and its row is the `execution_sessions` row with `kind = 'design'` and
`id` = the workflow's `sessionId`.

| Call | What it does |
|---|---|
| `POST /api/v1/workflows/{id}/input` | Queues `{"message": "…"}` or `{"a2uiAction": {"toolCallId": "…", "content": "…"}}`; `202`. `409 SESSION_RUN_IN_PROGRESS` while a turn is queued or running, the generation run and its post-run summary included |
| `GET /api/v1/workflows/{id}/messages` | The history, plus `streamCursor` and `running`; each message carries `senderUserId` |
| `GET /api/v1/workflows/{id}/stream?after=<streamCursor>` | The turn's AG-UI events as SSE; ends after the turn's terminal event |

Open the stream *before* posting the input if you want the whole turn. To see
which tools the agent actually called, look for `TOOL_CALL_START` events'
`toolCallName` rather than parsing every event. The agent may do less than you
asked in one turn — a request to change *and* delete something often comes
back as one edit plus a question — so assert on the tool calls you observed,
not on the ones you hoped for.

To see whose authority a turn ran with, drive it as a second developer: create
one with `POST /api/v1/users` (`"roles": ["developer"]`), sign in as them, and
`POST /api/v1/auth/password` first. A user an admin created must change the
password before any resource route answers anything but `403
PASSWORD_CHANGE_REQUIRED`. What the turn writes then carries their id in
`updated_by`, and their message carries it in `senderUserId`.

**Recovery after a crash** can be driven for real. Post input, poll the row
until `status = 'running'` with `active_run_id` set, and kill the process
listening on 8099 (`Stop-Process` on its `OwningProcess`). Then start the
backend again on the same `DB_URL`, and the runner resumes the turn with the
recovery prompt. Killing it while a *generation* is in its post-run summary
(row `running`, `pending_input` null, workflow still `generating`) should land
the workflow in `failed` on restart, without running the agent again.

## Gotchas

- **dulwich floods stderr** with per-object progress (`copying pack entries:
  N/M`), hundreds of KB per clone. Filter it or the log is unreadable:
  `Select-String -NotMatch "objects:|deltas:|pack entries|generating index"`.
- **GitHub answers 401, not 404, for a repository that does not exist** (it
  refuses to leak existence). So the "bad URL" path is an auth failure, not a
  not-found — worth remembering when picking a repo to force a clone failure.
- **MCP server URLs are DNS-resolved at create time** by the SSRF check in
  `infrastructure/url_safety.py`, so a made-up host like
  `https://mcp.invalid.example/mcp` is rejected with `422 VALIDATION_ERROR`
  before the row exists. To reach the *connect* path (and whatever runs before
  it, e.g. `${secret:…}` resolution), register a resolvable public host such as
  `https://example.com/mcp`: it passes validation, then fails the actual
  connection with `502 MCP_UNREACHABLE`.
- The Chrome extension may refuse `localhost:<port>`; if browser automation
  returns `Permission denied by user`, the UI cannot be driven from here.
- **A streamed turn that shows nothing until it ends** means something gzipped
  the SSE: `next start` compresses what it proxies unless the response says
  `Cache-Control: no-transform`, which every SSE route sets through
  `services/session_stream.py::SSE_HEADERS`. Check with
  `curl -N --compressed -D -` against port 3099 — `Content-Encoding: gzip` on a
  `text/event-stream` is the bug.
- **Filter the backend log with `grep --line-buffered`**, or the file lags
  minutes behind and reads as "the request never came".
- **An agent run's SSE sometimes never closes client-side.** The backend log
  shows `🏁 Streaming completed via final response` and `Runner closed.`, but the
  page stays on "Agent is thinking…" forever and — since polling pauses during a
  run — stops fetching `/messages` entirely. The reply is persisted: reload and
  it is there. Don't chase it through the app code; the data path is fine. When
  you need to check post-run behaviour, read the uvicorn access log's request
  sequence rather than the screen — an applied refresh shows up as `/messages`
  followed by `/users/{id}` and `/workflow-tasks`, and a skipped one as
  `/messages` alone.
