"""Tests that the Alembic migration set matches the current SQLModel metadata.

Guards against migration files drifting from the models they describe: if a
model changes without an accompanying migration, ``alembic upgrade head``
against a fresh database won't produce the same schema ``SQLModel.metadata``
declares, and this test catches that before it reaches a real deploy.

It runs against both dialects, because a migration can be valid on one and not
the other -- ``batch_alter_table`` rebuilds, partial-index predicates, and the
``JSON``/``jsonb`` variants all render differently. SQLite runs always, against
a file under ``tmp_path``. PostgreSQL runs only when ``A2FLOW_TEST_PG_URL``
names a reachable server, against a database created for the one test and
dropped afterwards -- a whole database rather than a schema, so the reflection
below sees exactly what the migrations built and nothing else.

Downgrades with data to clean up -- the ``builtin`` MCP transport's and the
built-in agent skill's -- are tested too, on SQLite only, and the input
requests' on both dialects, since it drops an enum type.
"""

import asyncio
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel

import models  # noqa: F401 -- registers every table on SQLModel.metadata
from alembic import command
from infrastructure.database import to_async_url

# The app's own upgrade, not a bare ``command.upgrade``: that would leave
# ``env.py`` to call ``fileConfig()``, which disables every logger that already
# exists and so breaks any ``caplog`` test that runs later in the same process.
from infrastructure.migrations import BACKEND_DIR, _upgrade_to_head
from tests._engine import PG_URL_ENV, pg_url


async def _run_on_server(base_url: str, statement: str) -> None:
    """Run one autocommit statement against the server's default database.

    ``CREATE DATABASE`` / ``DROP DATABASE`` cannot run inside a transaction, and
    neither can run from a connection to the database it names.

    Args:
        base_url: URL of any existing database on the target server.
        statement: The SQL to execute.
    """
    engine = create_async_engine(base_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(statement))
    finally:
        await engine.dispose()


def _diff(conn: Connection) -> list[Any]:
    """Return what autogenerate would still emit against the connected database.

    Args:
        conn: A synchronous connection, as handed over by ``run_sync``.

    Returns:
        Alembic's autogenerate operations, comparing ``SQLModel.metadata`` to
        the database: tables, columns, column types, nullability, and indexes.
        Empty when the migrations build exactly what the models declare.
    """
    diff: list[Any] = compare_metadata(
        MigrationContext.configure(conn), SQLModel.metadata
    )
    return diff


async def _diff_url(url: str) -> list[Any]:
    """Open ``url`` and compare its schema to the models through :func:`_diff`.

    Args:
        url: The database to inspect, in either sync or async driver form.

    Returns:
        Whatever :func:`_diff` reports for that database.
    """
    engine = create_async_engine(to_async_url(url))
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(_diff)
    finally:
        await engine.dispose()


@pytest.fixture(params=["sqlite", "postgresql"])
def migration_db(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """Point ``DB_URL`` at an empty database of the requested dialect.

    ``alembic/env.py`` resolves its URL from ``get_settings().db_url``, so
    setting the variable is all it takes to aim the migrations somewhere. The
    ``asyncio.run`` calls are deliberate: this fixture is synchronous because
    ``command.upgrade`` runs ``asyncio.run`` of its own inside Alembic's async
    ``env.py``, which would fail from inside an already-running loop.

    Args:
        request: Carries the dialect parameter.
        tmp_path: Per-test directory holding the SQLite database file.
        monkeypatch: Used to set ``DB_URL`` for the duration of the test.

    Yields:
        The URL of the empty database the migrations should build into.
    """
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'migration_test.db'}"
        monkeypatch.setenv("DB_URL", url)
        yield url
        return

    configured = pg_url()
    if configured is None:
        pytest.skip(f"{PG_URL_ENV} is not set; skipping the PostgreSQL dialect")
    base = make_url(to_async_url(configured))
    name = f"a2flow_migtest_{uuid.uuid4().hex[:12]}"
    base_url = base.render_as_string(hide_password=False)

    asyncio.run(_run_on_server(base_url, f'CREATE DATABASE "{name}"'))
    monkeypatch.setenv(
        "DB_URL", base.set(database=name).render_as_string(hide_password=False)
    )
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        # FORCE terminates any connection Alembic or the reflection left behind;
        # without it a stray one makes the drop fail and leaks the database.
        asyncio.run(_run_on_server(base_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


def test_upgrade_head_matches_model_metadata(migration_db: str) -> None:
    """``alembic check`` passes: autogenerate finds nothing left to migrate.

    Column types count too, not just names: a column a migration declares as
    ``Text`` while its model says ``str`` is invisible to every other test,
    which run on ``create_all()``, yet makes each later ``--autogenerate``
    emit a spurious ``alter_column``.
    """
    _upgrade_to_head()

    assert asyncio.run(_diff_url(migration_db)) == []


async def _users_password_nullable(url: str) -> bool:
    """Report whether the migrated ``users.password`` column accepts NULL.

    Args:
        url: The migrated database.

    Returns:
        ``True`` if the column is nullable.
    """
    engine = create_async_engine(to_async_url(url))
    try:
        async with engine.connect() as conn:
            columns = await conn.run_sync(lambda c: inspect(c).get_columns("users"))
    finally:
        await engine.dispose()
    return next(c["nullable"] for c in columns if c["name"] == "password")


def test_upgrade_head_makes_user_password_nullable(migration_db: str) -> None:
    """An SSO-only user has no password, so the migrated column must allow NULL."""
    _upgrade_to_head()

    assert asyncio.run(_users_password_nullable(migration_db)) is True


def _downgrade_builtin_transport() -> None:
    """Undo the revision that added the ``builtin`` MCP transport."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.downgrade(cfg, "ca6e55703967")


def _insert(db: Path, table: str, **values: object) -> None:
    """Insert one row with plain sqlite3, which enforces no foreign keys."""
    stamp = {"created_at": "2026-01-01", "updated_at": "2026-01-01"}
    row = {**stamp, "created_by": "u", "updated_by": "u", "tenant_id": "t", **values}
    with sqlite3.connect(db) as conn:
        conn.execute(
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        )


def _server(db: Path, server_id: str, transport: str) -> None:
    """Insert an MCP server row of the given transport."""
    empty = {"headers": "{}", "args": "[]", "env": "{}", "packages": "[]"}
    _insert(
        db, "mcp_servers", id=server_id, name=server_id, transport=transport, **empty
    )


def test_downgrade_removes_builtin_servers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old code cannot load a builtin row, so the downgrade deletes them."""
    db = tmp_path / "downgrade.db"
    monkeypatch.setenv("DB_URL", f"sqlite:///{db}")
    _upgrade_to_head()
    _server(db, "builtin-1", "builtin")
    _server(db, "http-1", "streamable_http")

    _downgrade_builtin_transport()

    with sqlite3.connect(db) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM mcp_servers")]
    assert ids == ["http-1"]


def test_downgrade_refuses_while_a_builtin_tool_is_still_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mock of a builtin tool would be left dangling, so the downgrade stops."""
    db = tmp_path / "downgrade.db"
    monkeypatch.setenv("DB_URL", f"sqlite:///{db}")
    _upgrade_to_head()
    _server(db, "builtin-1", "builtin")
    _insert(
        db,
        "mcp_tool_mocks",
        id="mock-1",
        name="mock-1",
        mcp_server_id="builtin-1",
        tool_name="send_email",
        responses="[]",
    )

    with pytest.raises(RuntimeError, match="mcp_tool_mocks"):
        _downgrade_builtin_transport()


def _downgrade_builtin_skill() -> None:
    """Undo the revision that added the built-in agent skill."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.downgrade(cfg, "b4d2e8f1a9c3")


def _skill(db: Path, skill_id: str, *, builtin: bool) -> None:
    """Insert an agent skill row, built-in or not."""
    _insert(
        db,
        "agent_skills",
        id=skill_id,
        name=skill_id,
        repo_url="",
        repo_path="",
        sync_status="ready",
        builtin=builtin,
    )


def test_downgrade_removes_builtin_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old code would treat a built-in skill as a broken repository, so it goes."""
    db = tmp_path / "downgrade.db"
    monkeypatch.setenv("DB_URL", f"sqlite:///{db}")
    _upgrade_to_head()
    _skill(db, "builtin-1", builtin=True)
    _skill(db, "git-1", builtin=False)

    _downgrade_builtin_skill()

    with sqlite3.connect(db) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM agent_skills")]
    assert ids == ["git-1"]


def test_downgrade_refuses_while_a_workflow_uses_the_builtin_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workflow on the built-in skill would be left dangling, so it stops."""
    db = tmp_path / "downgrade.db"
    monkeypatch.setenv("DB_URL", f"sqlite:///{db}")
    _upgrade_to_head()
    _skill(db, "builtin-1", builtin=True)
    _insert(
        db,
        "workflows",
        id="wf-1",
        name="wf-1",
        agent_skill_id="builtin-1",
        agent_skill_commit_sha="0" * 40,
        session_id="sess-1",
        status="draft",
    )

    with pytest.raises(RuntimeError, match="workflow"):
        _downgrade_builtin_skill()


def test_downgrading_input_requests_round_trips(migration_db: str) -> None:
    """The table and its enum type go, and upgrading again rebuilds them.

    On PostgreSQL the two values added to existing enums stay behind, so the
    second upgrade has to tolerate them.
    """
    _upgrade_to_head()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False

    command.downgrade(cfg, "d5f1a8c2e730")
    assert asyncio.run(_diff_url(migration_db)) != []

    _upgrade_to_head()
    assert asyncio.run(_diff_url(migration_db)) == []
