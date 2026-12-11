# A2Flow

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="website/static/img/logo-dark.svg">
  <img src="website/static/img/logo.svg" alt="A2Flow" width="96">
</picture>

**A2Flow is a chat-driven workflow engine, rebuilt from the ground up around an AI
agent.** Not an engine with an AI step bolted into it: an engine whose runtime *is* an
agent. It reads the procedure, plans the task graph, binds the tools each step needs,
pauses for the people who have to sign off, and executes the rest itself. The plan it
makes is kept as a workflow and run again: the flexibility of a chat session, with the
repeatability of a procedure.

There is no flowchart to draw and no diagram to return to. A workflow is not something
the agent takes part in — it is what the agent does.

📖 **[Read the manual](https://kaitoy.github.io/a2flow/)** ([日本語](https://kaitoy.github.io/a2flow/ja/) · [Español](https://kaitoy.github.io/a2flow/es/) · [简体中文](https://kaitoy.github.io/a2flow/zh-CN/) · [한국어](https://kaitoy.github.io/a2flow/ko/) · [Français](https://kaitoy.github.io/a2flow/fr/))

## Features

| | |
|---|---|
| **[Workflows designed in conversation](https://kaitoy.github.io/a2flow/docs/guides/workflows)** | Start from an [Agent Skill](https://kaitoy.github.io/a2flow/docs/guides/agent-skills) — a `SKILL.md` in a Git repository — and talk to the AI. It drafts the task graph, you adjust it, you publish it — and that published plan is what every run follows: an SOP you carry out with the AI. |
| **[A run is one shared chat](https://kaitoy.github.io/a2flow/docs/guides/workflow-executions)** | The requester presses **Run**, the agent walks the task graph — asking its questions through forms it draws into the chat — and the approver decides in the same thread. No ticket queue, no side channel. |
| **[Approvals that carry real authority](https://kaitoy.github.io/a2flow/docs/guides/approvals)** | Each task holds a short-lived X.509 certificate over exactly the tools it was granted. The MCP gateway refuses any call that does not present one, signed — a prompt injection cannot talk its way past it, and the agent cannot widen a grant afterwards. |
| **[MCP servers, sandboxed](https://kaitoy.github.io/a2flow/docs/guides/mcp-servers)** | Register the servers whose tools your workflows use. Third-party server code runs in a [separate proxy](https://kaitoy.github.io/a2flow/docs/architecture/mcp-gateway-and-proxy), away from the database credentials and API keys — and every launch gets [its own bubblewrap sandbox](https://kaitoy.github.io/a2flow/docs/architecture/mcp-gateway-and-proxy#per-launch-sandbox): a private process table, a read-only system, and a home directory no other tenant can touch. |
| **[Tool mocks](https://kaitoy.github.io/a2flow/docs/guides/tool-mocks)** | Exercise a draft workflow end to end with no side effects: mocked tools return a configured result, so no request reaches the server and nobody is emailed. |
| **[Secrets](https://kaitoy.github.io/a2flow/docs/guides/secrets)** | Named key/value bundles, referenced from server headers and environment as `${secret:name/key}` — never pasted into a form twice. |
| **[Append-only audit logs](https://kaitoy.github.io/a2flow/docs/guides/audit-logs)** | Every tool call the gateway allowed or refused, every certificate issued, every impersonated session, every mail sent. Nothing in the screens edits or removes a record. |
| **[Six languages](https://kaitoy.github.io/a2flow/docs/guides/users-and-groups#language)** | The screens come in English, Japanese, Spanish, Chinese, Korean and French. Each user picks theirs on their profile, or follows the browser. |
| **[Admin UI](https://kaitoy.github.io/a2flow/docs/guides/admin-ui)** | Thirteen sections that all behave the same way, over [multiple tenants](https://kaitoy.github.io/a2flow/docs/concepts/tenants), [role-based authorization](https://kaitoy.github.io/a2flow/docs/concepts/authorization), and [notifications](https://kaitoy.github.io/a2flow/docs/guides/notifications). |

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/img/readme-architecture-dark.svg">
  <img src="assets/img/readme-architecture.svg" alt="Architecture diagram of A2Flow: the frontend talks to the backend's AI agent over AG-UI/SSE, the agent clones Agent Skills and calls an LLM, and the backend's MCP gateway resolves secrets from HashiCorp Vault, writes to PostgreSQL, and routes tool calls through the MCP proxy sandbox to registered MCP servers.">
</picture>

The UI talks to the agent over the
[AG-UI protocol](https://docs.ag-ui.com/concepts/events), and the agent answers with more
than text: it draws [A2UI](https://a2ui.org/) surfaces — forms, choices, tables — into
the chat, and what the reader does with them comes back as the next turn. The agent works
from an [Agent Skill](https://kaitoy.github.io/a2flow/docs/guides/agent-skills) — a
`SKILL.md` in an external Git repository that A2Flow clones and keeps current — turning it
into a task graph it can run. Every record lives in PostgreSQL, the audit log among them,
append-only. A secret is held by name and
resolved only when it is used, from whichever store backs it: the database, encrypted, or
HashiCorp Vault, read live. No tool call reaches a server directly — the gateway decides
whether it may happen, and the MCP proxy is where it happens, a separate process because
it runs third-party code and so must not sit next to the database credentials or the API
keys. Inside it, each server launch is sealed in a sandbox of its own, so one tenant's
server can neither read another's secrets nor tamper with what runs next. See the
[architecture overview](https://kaitoy.github.io/a2flow/docs/architecture/overview) for
the full picture.

## Try the demo

https://github.com/user-attachments/assets/91c9efb4-b73e-4021-827e-c49878d71926

A public demo runs on Google Cloud at **<https://a2flow-demo.kaitoy.xyz/>**. Nothing to
install:

1. Choose **Create an account** under the sign-in form and confirm the email it sends —
   see [Signing up](https://kaitoy.github.io/a2flow/docs/getting-started/sign-up). You get
   a tenant of your own and are its Admin.
2. Register an LLM API key for your tenant — the demo runs on no key of its own. See
   [The tenant's LLM](https://kaitoy.github.io/a2flow/docs/guides/users-and-groups#tenant-llm).
3. Open **Admin Settings** and press **Load demo data**, then follow the
   [Walkthrough](https://kaitoy.github.io/a2flow/docs/getting-started/walkthrough). Its
   tools are mocked, so no cloud account is needed.

| | |
|---|---|
| **Daily reset** | Every tenant and everything in it is deleted every day at 18:00 UTC (03:00 JST) |
| **Availability** | The demo runs on a Spot VM, which Google may stop at any time; it starts again within a few minutes |
| **Size** | One small VM: two agent runs at a time, small uploads, and a cap on the number of tenants between resets |

Don't enter real credentials or data you need to keep. To run a demo like it yourself,
see [compose.demo.yml](compose.demo.yml) and
[scripts/create-demo-vm.sh](scripts/create-demo-vm.sh).

## Quick start

The whole stack — PostgreSQL, the backend, the outgoing-email worker, the MCP proxy, the
frontend, and Caddy in front of it all, serving HTTPS and routing `/api` straight to the
backend — comes up with [compose.yml](compose.yml):

```bash
echo SYSTEM_DEFAULT_LLM_API_KEY=your_google_api_key_here > .env
docker compose up --build
```

The first start takes longer than later ones: the images are built and the database
schema is created. When it settles, open **<https://localhost>**. The browser warns about
the certificate, issued by Caddy's own local authority, until you trust that authority — see
[Run with Docker Compose](https://kaitoy.github.io/a2flow/docs/getting-started/docker-compose#https).

Sign in as the seeded `admin` user. Its password comes from `ADMIN_PASSWORD` in `.env`;
leave that unset and one is generated and printed to `docker compose logs backend` on
first start — as is the `root` password.

For something to run straight away, open **Admin Settings** and press **Load demo data**:
the [Walkthrough](https://kaitoy.github.io/a2flow/docs/getting-started/walkthrough) then plays
an approval-gated "launch an EC2 instance" (or "restart a GKE workload") workflow from
generation to approval, signing in once and impersonating a developer, a reviewer, a
requester, and an approver in turn. Any tenant's admin can load (and clear) its own copy.
[Demo data](https://kaitoy.github.io/a2flow/docs/getting-started/demo-data) lists what is
loaded, and how to play it through with tool mocks, without an AWS account.

To use a model other than Google Gemini, see
[LLM configuration](https://kaitoy.github.io/a2flow/docs/getting-started/llm-configuration).
To run the backend and the frontend directly instead of in containers, see
[Quick start](https://kaitoy.github.io/a2flow/docs/getting-started/quick-start).

## Documentation

The user and operator manual lives at **<https://kaitoy.github.io/a2flow/>**
([日本語](https://kaitoy.github.io/a2flow/ja/), [Español](https://kaitoy.github.io/a2flow/es/),
[简体中文](https://kaitoy.github.io/a2flow/zh-CN/), [한국어](https://kaitoy.github.io/a2flow/ko/),
[Français](https://kaitoy.github.io/a2flow/fr/)). It is built from [`website/`](website/)
and deployed by [pages.yml](.github/workflows/pages.yml).

| | |
|---|---|
| [Introduction](https://kaitoy.github.io/a2flow/docs/intro) | What A2Flow is: an agent that is the workflow, not a step inside one |
| [Quick start](https://kaitoy.github.io/a2flow/docs/getting-started/quick-start) | Get the backend and the frontend running |
| [Terminology](https://kaitoy.github.io/a2flow/docs/concepts/terminology) | Workflows, design sessions, executions, workflow sessions |
| [Roles and authorization](https://kaitoy.github.io/a2flow/docs/concepts/authorization) | Who may do what |
| [Guides](https://kaitoy.github.io/a2flow/docs/guides/workflows) | One page per feature, from workflows to notifications |
| [Configuration reference](https://kaitoy.github.io/a2flow/docs/operations/configuration) | Every environment variable the backend reads |
| [Deployment](https://kaitoy.github.io/a2flow/docs/operations/deployment) | Reverse proxies, scaling, what has to persist |

## License

Apache License 2.0 — see [LICENSE](LICENSE).

## Contributing

```
a2flow/
├── backend/   # FastAPI + Google ADK agent (Python)
├── frontend/  # Next.js 16 chat UI (TypeScript)
└── website/   # The manual site (Docusaurus → GitHub Pages)
```

The toolchain is pinned in [mise.toml](mise.toml) and the git hooks run every check, so
setting up is three commands from the repository root:

```bash
mise install        # Python, Node.js, pnpm, uv, lefthook at the pinned versions
lefthook install    # wire the pre-commit / pre-push hooks into .git/hooks/
cd backend && uv sync && cd ../frontend && pnpm install
```

Then the tests:

```bash
cd backend && uv run pytest       # parallel via pytest-xdist; no API keys needed
cd frontend && pnpm test          # vitest + Testing Library + MSW on happy-dom
```

**[CONTRIBUTING.md](CONTRIBUTING.md)** has the rest: running the two services locally,
bumping a pinned version, testing against PostgreSQL, the OpenAPI → Zod contract, and
building the manual site.
