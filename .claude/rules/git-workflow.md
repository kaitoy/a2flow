# Git hooks (lefthook)

Pre-commit / pre-push hooks run linters, formatters, type checkers, and tests automatically. Configuration lives in [lefthook.yml](../../lefthook.yml).

[lefthook](https://lefthook.dev/) is pinned in [mise.toml](../../mise.toml), so `mise install` (see [Setting up](../../CONTRIBUTING.md#0-toolchain-mise)) already provides the binary. If you are not using mise, install it once per machine:

| OS | Command |
|---|---|
| Windows | `winget install Evilmartians.Lefthook` (or `scoop install lefthook`) |
| macOS | `brew install lefthook` |
| Linux | See [installation docs](https://lefthook.dev/installation/) |

Either way, wire the hooks into `.git/hooks/` once per clone, from the repository root:

```bash
lefthook install
```

**pre-commit** (parallel; `pytest` itself also runs in parallel via `pytest-xdist`): `ruff check` / `ruff format --check` / `mypy` / `pytest` on the backend, `biome ci` / `vitest run` on the frontend. Each job is gated by a `glob` so backend-only or frontend-only commits skip the other side's jobs.

**pre-push** (sequential, each gated by a `glob` like pre-commit): `next build` on frontend changes to catch type errors and missing `zod.gen` exports, and the manual site's `pnpm run build` on `website/` changes to catch broken links in any locale — the same check [pages.yml](../../.github/workflows/pages.yml) runs before deploying.

To skip the hooks for an emergency commit, set `LEFTHOOK=0` (e.g. `LEFTHOOK=0 git commit ...`).
