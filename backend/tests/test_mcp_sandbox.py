"""Tests for the per-launch bubblewrap sandbox around stdio MCP servers."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from infrastructure.mcp_client import StdioConnection
from infrastructure.mcp_sandbox import ENV_PREFIX, SANDBOX_HOME, wrap
from repositories.exceptions import McpConnectionError

TENANT = "0190a2b4-0000-7000-8000-000000000001"


def _connection(tenant_id: str | None = TENANT) -> StdioConnection:
    return StdioConnection(
        command="npx",
        args=["-y", "pkg", "--token", "s3cret"],
        env={"API_KEY": "s3cret"},
        raw_args=["-y", "pkg", "--token", "${env:API_KEY}"],
        tenant_id=tenant_id,
    )


def test_wrap_isolates_the_launch_in_its_tenants_home(tmp_path: Path) -> None:
    wrapped = wrap(_connection(), tmp_path)

    assert wrapped.command == "/usr/bin/bwrap"
    args = wrapped.args
    # Own PID namespace and /proc, killed with its parent, read-only root.
    for flag in ("--unshare-all", "--die-with-parent", "--new-session"):
        assert flag in args
    assert args[args.index("--proc") + 1] == "/proc"
    assert args[args.index("--ro-bind") + 1 : args.index("--ro-bind") + 3] == ["/", "/"]
    # The tenant's directory, created on demand, is the only persistent write.
    home = tmp_path / TENANT
    assert home.is_dir()
    assert args[args.index("--bind") + 1 : args.index("--bind") + 3] == [
        str(home),
        SANDBOX_HOME,
    ]
    assert args[
        args.index("/var/lib/a2flow") - 1 : args.index("/var/lib/a2flow") + 1
    ] == ["--tmpfs", "/var/lib/a2flow"]
    # The original command follows the in-sandbox env restorer unchanged.
    inner = args[args.index("--") + 1 :]
    assert inner[:4] == [sys.executable, "-I", "-S", "-c"]
    assert inner[5:] == ["npx", "-y", "pkg", "--token", "s3cret"]
    # The label still shows the unexpanded argv, never the secret.
    assert "s3cret" not in wrapped.label


def test_wrap_keeps_the_user_env_away_from_the_launcher(tmp_path: Path) -> None:
    """A developer's env reaches only the sandboxed command, never via argv.

    bwrap is found by absolute path, and every variable of the server's env is
    renamed under a prefix the loader and bwrap ignore, so a planted ``bwrap``
    on a developer PATH or an LD_PRELOAD cannot run outside the sandbox
    (security finding F2). The values travel in the environment, which only
    the proxy's user can read -- not in argv, which every process and any
    exec-auditing tool can.
    """
    connection = StdioConnection(
        command="npx",
        env={
            "PATH": f"{SANDBOX_HOME}/bin",
            "LD_PRELOAD": f"{SANDBOX_HOME}/x.so",
            "API_KEY": "s3cret",
        },
        tenant_id=TENANT,
    )

    wrapped = wrap(connection, tmp_path)

    assert wrapped.command == "/usr/bin/bwrap"
    assert all(name.startswith(ENV_PREFIX) for name in wrapped.env)
    assert wrapped.env[f"{ENV_PREFIX}PATH"] == f"{SANDBOX_HOME}/bin"
    assert wrapped.env[f"{ENV_PREFIX}LD_PRELOAD"] == f"{SANDBOX_HOME}/x.so"
    assert wrapped.env[f"{ENV_PREFIX}API_KEY"] == "s3cret"
    assert wrapped.env[f"{ENV_PREFIX}HOME"] == SANDBOX_HOME
    assert not any("s3cret" in arg for arg in wrapped.args)


@pytest.mark.skipif(
    sys.platform == "win32", reason="os.execvpe does not replace the process here"
)
def test_the_env_restorer_hands_the_command_only_the_prefixed_env(
    tmp_path: Path,
) -> None:
    """What runs inside the sandbox sees the original names, and nothing else."""
    wrapped = wrap(
        StdioConnection(
            command=sys.executable,
            args=["-c", "import json, os; print(json.dumps(dict(os.environ)))"],
            env={"API_KEY": "s3cret", "LD_PRELOAD": "x.so"},
            tenant_id=TENANT,
        ),
        tmp_path,
    )
    inner = wrapped.args[wrapped.args.index("--") + 1 :]

    completed = subprocess.run(  # noqa: S603 -- fixed argv, no shell
        inner,
        env={**wrapped.env, "OUTSIDE": "launcher-only"},
        capture_output=True,
        encoding="utf-8",
        check=True,
    )

    env = json.loads(completed.stdout)
    assert env["API_KEY"] == "s3cret"
    assert env["LD_PRELOAD"] == "x.so"
    assert env["HOME"] == SANDBOX_HOME
    assert "OUTSIDE" not in env
    assert not any(name.startswith(ENV_PREFIX) for name in env)


@pytest.mark.parametrize("tenant_id", [None, "", "../other", "not-a-uuid"])
def test_wrap_refuses_a_launch_without_a_valid_tenant(
    tmp_path: Path, tenant_id: str | None
) -> None:
    with pytest.raises(McpConnectionError):
        wrap(_connection(tenant_id), tmp_path)
    assert list(tmp_path.iterdir()) == []
