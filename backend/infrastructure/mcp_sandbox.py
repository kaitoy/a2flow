"""Wrap a stdio MCP server's launch in a per-launch bubblewrap sandbox.

Every stdio server -- an ``npx``/``uvx`` package or a ``script`` runner -- is
third-party or tenant-written code, and the MCP proxy launches all of them,
for every tenant, as one Unix user. Without a sandbox, one launch could read
another's resolved secrets from ``/proc/<pid>/environ``, outlive its call by
calling ``setsid``, or rewrite the runners and package caches the next
tenant's launch loads.

:func:`wrap` turns a connection into the same command run under ``bwrap``:

* ``--unshare-all`` (user, PID, IPC, UTS, cgroup) with a fresh ``/proc``: the
  launch sees only its own processes, so no other launch's environment or
  ``argv`` is readable.
* ``--die-with-parent``: when the call ends and ``bwrap`` goes, PID 1 of the
  namespace goes with it, and the kernel kills everything left inside --
  including a grandchild that escaped the process group.
* ``--ro-bind / /``: the system, the application tree, and the runners are
  read-only. The proxy's own state under ``/var/lib/a2flow`` (its TLS private
  key) is hidden behind an empty tmpfs.
* The only writable places are a scratch ``/tmp`` and ``HOME``, which is bound
  from ``<sandbox_dir>/<tenant_id>``: ``npx``, ``uv`` and the script runners
  keep their package caches under ``HOME``, so a cache is shared within a
  tenant and never across tenants.
* ``bwrap`` is launched by absolute path, and every variable of the server's
  ``env`` travels to it renamed under :data:`ENV_PREFIX`, a name neither the
  dynamic loader nor bwrap acts on. A small Python step *inside* the sandbox
  (:data:`_RESTORE_ENV`) strips the prefix and execs the command with exactly
  that environment. A developer-supplied ``PATH`` or ``LD_PRELOAD`` therefore
  takes effect only for the sandboxed command -- never for the launcher, which
  runs outside every namespace. The values stay in the environment, readable
  only by the proxy's own user, rather than in ``argv``, which every process
  and any exec-auditing tool can read.

The network namespace is shared on purpose: a server's job is to reach the
outside world, and what the proxy container can reach is already bounded by
its Docker network.
"""

import subprocess
import sys
import uuid
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from mcp.client.stdio import get_default_environment

from repositories.exceptions import McpConnectionError

if TYPE_CHECKING:  # mcp_client imports this module when it launches a server
    from infrastructure.mcp_client import StdioConnection

#: ``HOME`` inside the sandbox; the tenant's directory is bound here.
SANDBOX_HOME = "/home/a2flow"

#: The proxy's own state, hidden from every launch.
_HIDDEN_DIR = "/var/lib/a2flow"

#: Where the proxy image's ``bubblewrap`` package installs the launcher.
_BWRAP = "/usr/bin/bwrap"

#: Prefix every variable of a server's ``env`` carries on its way through
#: ``bwrap``, so none of them is read by the loader or by bwrap itself.
ENV_PREFIX = "A2FLOW_SANDBOX_ENV_"

#: Run inside the sandbox as ``python -I -S -c``: keeps only the prefixed
#: variables, under their original names, and execs ``argv[1:]`` with them.
_RESTORE_ENV = (
    "import os, sys\n"
    f"p = {ENV_PREFIX!r}\n"
    "env = {k[len(p):]: v for k, v in os.environ.items() if k.startswith(p)}\n"
    "os.execvpe(sys.argv[1], sys.argv[1:], env)\n"
)


def wrap(connection: "StdioConnection", sandbox_dir: Path) -> "StdioConnection":
    """Return ``connection`` with its command run inside a bubblewrap sandbox.

    Args:
        connection: The stdio server to launch; its ``tenant_id`` picks the
            home directory.
        sandbox_dir: Directory holding one home directory per tenant.

    Returns:
        A connection that runs ``/usr/bin/bwrap`` and, after ``--``, the
        :data:`_RESTORE_ENV` step followed by the original command. Its ``env``
        is the original one (over the SDK's safe defaults, with ``HOME`` set
        to :data:`SANDBOX_HOME`), every name prefixed with :data:`ENV_PREFIX`.
        ``raw_args`` stays the original, unexpanded ``argv`` so the label
        never shows a secret.

    Raises:
        McpConnectionError: If the connection carries no tenant, or one that is
            not a UUID -- the id becomes a path segment, so anything else is
            refused rather than sanitized.
    """
    try:
        tenant = str(uuid.UUID(connection.tenant_id or ""))
    except ValueError:
        raise McpConnectionError(
            connection.label, "stdio launch has no valid tenant for its sandbox"
        ) from None
    home = sandbox_dir / tenant
    home.mkdir(parents=True, exist_ok=True)
    inner_env = {**get_default_environment(), **connection.env, "HOME": SANDBOX_HOME}
    # fmt: off
    args = [
        "--die-with-parent", "--new-session",
        "--unshare-all", "--share-net",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--tmpfs", _HIDDEN_DIR,
        "--tmpfs", "/home",
        "--bind", str(home), SANDBOX_HOME,
        "--chdir", SANDBOX_HOME,
        "--", sys.executable, "-I", "-S", "-c", _RESTORE_ENV,
        connection.command, *connection.args,
    ]
    # fmt: on
    return replace(
        connection,
        command=_BWRAP,
        args=args,
        env={ENV_PREFIX + name: value for name, value in inner_env.items()},
        raw_args=connection.args
        if connection.raw_args is None
        else connection.raw_args,
    )


def probe(sandbox_dir: Path) -> str | None:
    """Launch ``true`` the way :func:`wrap` launches a server, once.

    Called at proxy startup, so a host or container that cannot create the
    sandbox -- ``bwrap`` missing, user namespaces blocked by seccomp or
    AppArmor, a fresh ``/proc`` refused -- stops the proxy there instead of
    leaving it healthy while every stdio launch fails.

    Args:
        sandbox_dir: The directory :func:`wrap` will be given.

    Returns:
        ``None`` when the sandbox works, else why it does not.
    """
    from infrastructure.mcp_client import StdioConnection

    probe_tenant = str(uuid.UUID(int=0))
    wrapped = wrap(StdioConnection(command="true", tenant_id=probe_tenant), sandbox_dir)
    try:
        completed = subprocess.run(  # noqa: S603 -- fixed argv, no shell
            [wrapped.command, *wrapped.args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if completed.returncode != 0:
        return completed.stderr.strip() or f"bwrap exited {completed.returncode}"
    return None
