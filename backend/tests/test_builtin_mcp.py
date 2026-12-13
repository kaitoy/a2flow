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
from infrastructure.mcp_gateway import (
    CallToolRequest,
    ListToolsRequest,
    McpGateway,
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
from models.tenant import TenantCreate
from models.user import SYSTEM_USER_ID
from models.workflow_execution import WorkflowExecution
from repositories.exceptions import McpServerValidationError, ReferencedError
from repositories.mcp_server import SqlMCPServerRepository
from repositories.tenant import SqlTenantRepository
from services.mcp_server import MCPServerService
from tests._engine import make_test_engine
from tests._seed import DEFAULT_TEST_TENANT_ID, enable_smtp, seed_tenant, seed_users

_ARGS: dict[str, Any] = {
    "to": ["a@example.com", "b@example.com"],
    "subject": "Report",
    "body": "Done.",
}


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
            db, DEFAULT_TEST_TENANT_ID, builtin_mcp.SEND_EMAIL_TOOL, arguments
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
        result = await builtin_mcp.call_tool(db, DEFAULT_TEST_TENANT_ID, "nope", {})
    assert result.is_error is True


async def test_gateway_lists_and_calls_the_builtin_server(engine: AsyncEngine) -> None:
    await _enable_smtp(engine)
    async with AsyncSession(engine) as db:
        db.add(
            WorkflowExecution(
                session_id="sess-1",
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
        )
        await db.commit()
    principal = McpPrincipal(kind=PrincipalKind.agent_run, session_id="sess-1")
    gateway = McpGateway(policies=[])

    [listing] = await gateway.list_tools(ListToolsRequest(principal))
    assert listing.server_name == BUILTIN_SERVER_NAME
    assert [t.name for t in listing.tools] == [builtin_mcp.SEND_EMAIL_TOOL]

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
    assert [t.name for t in tools] == [builtin_mcp.SEND_EMAIL_TOOL]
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
