"""Tests for the built-in MCP server and its ``send_email`` tool.

Covers ``infrastructure.builtin_mcp`` directly, the gateway and admin-service
paths that answer a ``builtin`` row from it, the rules that keep the row out of
reach of the API, and the seeding that gives every tenant one.
"""

from collections.abc import AsyncGenerator
from typing import Any

import pytest
import pytest_asyncio
from mcp import types
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure import builtin_mcp
from infrastructure.bootstrap import seed_builtin_mcp_servers
from infrastructure.document_render import CONTENT_TYPES
from infrastructure.mcp_gateway import (
    CallToolRequest,
    ListToolsRequest,
    McpGateway,
    McpIdentity,
    McpPrincipal,
    PrincipalKind,
)
from infrastructure.secret_resolver import tenant_secret_resolver
from models.mcp_server import (
    BUILTIN_SERVER_NAME,
    MCPServer,
    MCPServerCreate,
    MCPServerUpdate,
    McpTransport,
)
from models.mcp_tool_mock import MCPToolMock
from models.outbound_email import OutboundEmail, OutboundEmailStatus
from models.session_file import SessionFileOrigin
from models.tenant import TenantCreate
from models.user import SYSTEM_USER_ID
from models.workflow_execution import WorkflowExecution
from repositories.exceptions import McpServerValidationError, ReferencedError
from repositories.mcp_server import SqlMCPServerRepository
from repositories.session_file import SqlSessionFileRepository
from repositories.tenant import SqlTenantRepository
from services.mcp_server import MCPServerService
from tests._engine import make_test_engine
from tests._seed import DEFAULT_TEST_TENANT_ID, enable_smtp, seed_tenant, seed_users

_ARGS: dict[str, Any] = {
    "to": ["a@example.com", "b@example.com"],
    "subject": "Report",
    "body": "Done.",
}

#: Every tool the built-in server advertises, in order.
_TOOL_NAMES = [builtin_mcp.SEND_EMAIL_TOOL, builtin_mcp.CONVERT_SESSION_FILE_TOOL]


def _identity(execution_id: str | None = None) -> McpIdentity:
    """A caller in the default test tenant, from ``execution_id``'s run if given."""
    return McpIdentity(tenant_id=DEFAULT_TEST_TENANT_ID, execution_id=execution_id)


async def _seed_run(eng: AsyncEngine, session_id: str) -> str:
    """Seed a WorkflowExecution on ``session_id`` and return its id."""
    async with AsyncSession(eng) as db:
        execution = WorkflowExecution(
            session_id=session_id,
            name="wf",
            agent_skill_id="skill-1",
            agent_skill_name="skill",
            agent_skill_repo_url="https://example.com/repo",
            agent_skill_repo_path=".",
            initiator_id=SYSTEM_USER_ID,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        )
        # Read before the commit expires it.
        execution_id = execution.id
        db.add(execution)
        await db.commit()
        return execution_id


@pytest_asyncio.fixture()
async def engine(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[AsyncEngine, None]:
    """A throwaway database with one tenant and its built-in server."""
    eng = await make_test_engine()
    await seed_users(eng)
    await seed_tenant(eng)
    async with AsyncSession(eng) as db:
        await seed_builtin_mcp_servers(db)
    monkeypatch.setattr("infrastructure.database.engine", eng)
    yield eng
    await eng.dispose()


async def _enable_smtp(eng: AsyncEngine) -> None:
    """Switch email delivery on, through a session of its own."""
    async with AsyncSession(eng) as db:
        await enable_smtp(db)


async def _queued(eng: AsyncEngine) -> list[OutboundEmail]:
    """Return every queued message."""
    async with AsyncSession(eng) as db:
        return list((await db.exec(select(OutboundEmail))).all())


async def _builtin_ids(eng: AsyncEngine) -> list[str]:
    """Return the ids of every built-in server row, across tenants."""
    async with AsyncSession(eng) as db:
        stmt = select(MCPServer.id).where(
            col(MCPServer.transport) == McpTransport.builtin
        )
        return list((await db.exec(stmt)).all())


async def _call(eng: AsyncEngine, arguments: dict[str, Any]) -> types.CallToolResult:
    """Run ``send_email`` in the default test tenant."""
    async with AsyncSession(eng) as db:
        return await builtin_mcp.call_tool(
            db, _identity(), builtin_mcp.SEND_EMAIL_TOOL, arguments
        )


def _text(result: types.CallToolResult) -> str:
    """Return the result's text content."""
    return " ".join(b.text for b in result.content if isinstance(b, types.TextContent))


async def test_send_email_queues_one_message_per_recipient(engine: AsyncEngine) -> None:
    await _enable_smtp(engine)
    result = await _call(engine, _ARGS)
    assert result.is_error is not True
    queued = await _queued(engine)
    assert sorted(e.to_email for e in queued) == _ARGS["to"]
    assert {e.status for e in queued} == {OutboundEmailStatus.pending}
    assert {e.tenant_id for e in queued} == {DEFAULT_TEST_TENANT_ID}
    assert all(e.notification_id is None and e.subject == "Report" for e in queued)
    assert all(e.id in _text(result) for e in queued)


async def test_send_email_fails_while_delivery_is_off(engine: AsyncEngine) -> None:
    result = await _call(engine, _ARGS)
    assert result.is_error is True
    assert "not configured" in _text(result)
    assert await _queued(engine) == []


@pytest.mark.parametrize(
    "arguments",
    [
        {**_ARGS, "to": ["not-an-address"]},
        {**_ARGS, "to": []},
        {**_ARGS, "to": [f"u{i}@example.com" for i in range(21)]},
        {**_ARGS, "subject": ""},
        {**_ARGS, "subject": "Hi\nBcc: x@example.com"},
        {**_ARGS, "cc": ["c@example.com"]},
    ],
)
async def test_send_email_rejects_bad_arguments(
    engine: AsyncEngine, arguments: dict[str, Any]
) -> None:
    await _enable_smtp(engine)
    result = await _call(engine, arguments)
    assert result.is_error is True
    assert await _queued(engine) == []


async def test_unknown_builtin_tool_is_a_tool_error(engine: AsyncEngine) -> None:
    async with AsyncSession(engine) as db:
        result = await builtin_mcp.call_tool(db, _identity(), "nope", {})
    assert result.is_error is True


async def _run_with_file(eng: AsyncEngine, data: bytes) -> tuple[str, str]:
    """Seed a run whose session holds ``report.md``; return (run id, file id)."""
    execution_id = await _seed_run(eng, "sess-doc")
    async with AsyncSession(eng) as db:
        stored = await SqlSessionFileRepository(
            db, tenant_id=DEFAULT_TEST_TENANT_ID
        ).create(
            execution_id,
            name="report.md",
            data=data,
            content_type="text/markdown",
            origin=SessionFileOrigin.agent,
            user_id=SYSTEM_USER_ID,
        )
        return execution_id, stored.id


_REPORT = "# 報告書\n\n**完了**しました。\n\n| 項目 | 値 |\n|---|---|\n| 件数 | 3 |\n\n- a\n  - b\n"


@pytest.mark.parametrize(
    ("fmt", "magic", "content_type"),
    [
        ("pdf", b"%PDF-", "application/pdf"),
        ("docx", b"PK", CONTENT_TYPES["docx"]),
    ],
)
async def test_convert_session_file_adds_the_rendered_file(
    engine: AsyncEngine, fmt: str, magic: bytes, content_type: str
) -> None:
    execution_id, file_id = await _run_with_file(engine, _REPORT.encode())
    async with AsyncSession(engine) as db:
        result = await builtin_mcp.call_tool(
            db,
            _identity(execution_id),
            builtin_mcp.CONVERT_SESSION_FILE_TOOL,
            {"file_id": file_id, "format": fmt},
        )
    assert result.is_error is not True, _text(result)
    async with AsyncSession(engine) as db:
        repo = SqlSessionFileRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID)
        files = await repo.list_for_execution(execution_id)
        [converted] = [f for f in files if f.id != file_id]
        stored = await repo.get(execution_id, converted.id)
    assert converted.name == f"report.{fmt}"
    assert converted.content_type == content_type
    assert converted.origin is SessionFileOrigin.agent
    assert stored is not None and stored.data.startswith(magic)
    assert converted.id in _text(result)


async def test_convert_session_file_refuses_what_it_cannot_convert(
    engine: AsyncEngine,
) -> None:
    execution_id, binary_id = await _run_with_file(engine, b"\xff\xfe\x00")
    cases: list[tuple[dict[str, Any], str | None]] = [
        ({"file_id": binary_id, "format": "pdf"}, execution_id),  # not text
        ({"file_id": "missing", "format": "pdf"}, execution_id),  # no such file
        ({"file_id": binary_id, "format": "odt"}, execution_id),  # bad format
        ({"file_id": binary_id, "format": "pdf"}, None),  # outside a run
    ]
    for arguments, run_id in cases:
        async with AsyncSession(engine) as db:
            result = await builtin_mcp.call_tool(
                db, _identity(run_id), builtin_mcp.CONVERT_SESSION_FILE_TOOL, arguments
            )
        assert result.is_error is True, arguments


async def test_convert_session_file_reports_a_render_failure_as_a_tool_error(
    engine: AsyncEngine,
) -> None:
    """Content the renderer refuses comes back as ``isError``, not an exception."""
    # python-docx refuses a form feed: it is not a character XML may hold.
    execution_id, file_id = await _run_with_file(engine, b"# Report\n\npage\x0cbreak\n")
    async with AsyncSession(engine) as db:
        result = await builtin_mcp.call_tool(
            db,
            _identity(execution_id),
            builtin_mcp.CONVERT_SESSION_FILE_TOOL,
            {"file_id": file_id, "format": "docx"},
        )
    assert result.is_error is True
    assert "Could not convert 'report.md' to docx" in _text(result)


async def test_gateway_lists_and_calls_the_builtin_server(engine: AsyncEngine) -> None:
    await _enable_smtp(engine)
    await _seed_run(engine, "sess-1")
    principal = McpPrincipal(kind=PrincipalKind.agent_run, session_id="sess-1")
    gateway = McpGateway(policies=[])

    [listing] = await gateway.list_tools(ListToolsRequest(principal))
    assert listing.server_name == BUILTIN_SERVER_NAME
    assert [t.name for t in listing.tools] == _TOOL_NAMES

    [server_id] = await _builtin_ids(engine)
    result = await gateway.call_tool(
        CallToolRequest(principal, server_id, builtin_mcp.SEND_EMAIL_TOOL, _ARGS)
    )
    assert result.is_error is not True
    assert len(await _queued(engine)) == 2


async def test_builtin_server_cannot_be_created_changed_or_deleted(
    engine: AsyncEngine,
) -> None:
    with pytest.raises(ValidationError):
        MCPServerCreate(name="x", transport=McpTransport.builtin)
    [server_id] = await _builtin_ids(engine)
    async with AsyncSession(engine) as db:
        service = MCPServerService(
            SqlMCPServerRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID),
            tenant_secret_resolver(db, DEFAULT_TEST_TENANT_ID),
            DEFAULT_TEST_TENANT_ID,
            secrets_for_tenant=lambda t: tenant_secret_resolver(db, t),
        )
        with pytest.raises(McpServerValidationError):
            await service.update(
                server_id, MCPServerUpdate(description="x"), user_id=SYSTEM_USER_ID
            )
        with pytest.raises(McpServerValidationError):
            await service.delete(server_id)
        tools = await service.list_tools(server_id)
    assert [t.name for t in tools] == _TOOL_NAMES
    assert await _builtin_ids(engine) == [server_id]


async def test_seeding_is_idempotent_and_covers_every_tenant(
    engine: AsyncEngine,
) -> None:
    await seed_tenant(engine, "tenant-other")
    async with AsyncSession(engine) as db:
        await seed_builtin_mcp_servers(db)
        await seed_builtin_mcp_servers(db)
    assert len(await _builtin_ids(engine)) == 2


async def test_tenant_create_and_delete_carry_the_builtin_server(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as db:
        tenant = await SqlTenantRepository(db).create(
            TenantCreate(name="acme", display_name="Acme"), user_id=SYSTEM_USER_ID
        )
        tenant_id = tenant.id
    assert len(await _builtin_ids(engine)) == 2
    async with AsyncSession(engine) as db:
        await SqlTenantRepository(db).delete(tenant_id)
    assert len(await _builtin_ids(engine)) == 1


async def test_seeding_skips_a_tenant_whose_server_already_has_the_name(
    engine: AsyncEngine,
) -> None:
    await seed_tenant(engine, "tenant-other")
    async with AsyncSession(engine) as db:
        db.add(
            MCPServer(
                name=BUILTIN_SERVER_NAME,
                transport=McpTransport.streamable_http,
                url="https://mcp.example.com/mcp",
                tenant_id="tenant-other",
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await db.commit()
        await seed_builtin_mcp_servers(db)
    assert len(await _builtin_ids(engine)) == 1


async def test_tenant_delete_reports_a_used_builtin_server_as_referenced(
    engine: AsyncEngine,
) -> None:
    [server_id] = await _builtin_ids(engine)
    async with AsyncSession(engine) as db:
        db.add(
            MCPToolMock(
                name="mock",
                mcp_server_id=server_id,
                tool_name=builtin_mcp.SEND_EMAIL_TOOL,
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await db.commit()
        with pytest.raises(ReferencedError):
            await SqlTenantRepository(db).delete(DEFAULT_TEST_TENANT_ID)
