"""Tests for the tool calls a form makes by itself while a person fills it in.

The task is started by the real tool, so it holds a real certificate, and the
call goes through the real gateway; only the connection to the MCP server is
faked.
"""

import asyncio
import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient
from mcp import types
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.form_calls import _options
from infrastructure.form_values import coerce_to_schema
from infrastructure.input_request_tools import request_input
from infrastructure.mcp_client import McpConnection
from models.mcp_server import MCPServer, McpTransport
from models.mcp_tool_invocation import MCPToolInvocation
from models.user import SYSTEM_USER_ID
from models.workflow_execution import WorkflowExecution
from services.session_runner import SessionRunner
from tests._a2ui import form_call, form_turn
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_users
from tests._workflow import (
    add_template,
    create_skill,
    generate_workflow,
    publish_workflow,
)
from tests.test_input_requests import DAN
from tests.test_mcp_tool_certificate import _insert_approval
from tests.test_session_runner import StartingAgent, runner_env

__all__ = ["runner_env"]  # the fixture, used by name

Env = tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock]


class FormAgent(StartingAgent):
    """Starts the task for real, then draws a form, for ``assignee`` if given."""

    def __init__(self, *args: Any, assignee: str | None = None) -> None:
        super().__init__(*args)
        self.scripts = [form_turn(form_call("form-1"))]
        self.assignee = assignee

    async def run(self, input_data: Any) -> Any:
        if self.assignee:
            await request_input("Host", self.context, assignee=self.assignee)
        async for event in super().run(input_data):
            yield event


class FakeServer:
    """The MCP server's side: answers every call with ``result``."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.result: Any = {"hosts": []}
        self.is_error = False
        self.delay = 0.0
        self.properties: dict[str, Any] = {}
        self.listings = 0

    async def list_tools(self, connection: McpConnection) -> list[types.Tool]:
        """Advertise ``find_hosts``, taking ``properties``."""
        self.listings += 1
        schema = {"type": "object", "properties": self.properties}
        return [types.Tool(name="find_hosts", input_schema=schema)]

    async def __call__(
        self,
        connection: McpConnection,
        tool_name: str,
        arguments: dict[str, Any],
        **kwargs: Any,
    ) -> types.CallToolResult:
        self.calls.append((tool_name, arguments))
        await asyncio.sleep(self.delay)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(self.result))],
            is_error=self.is_error,
        )


@pytest.fixture()
def mcp(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    """The faked MCP server every call reaches."""
    fake = FakeServer()
    monkeypatch.setattr("infrastructure.mcp_client.call_server_tool", fake)
    monkeypatch.setattr("infrastructure.mcp_client.list_server_tools", fake.list_tools)
    return fake


async def _open_form(
    env: Env, *, flagged: bool = True, assignee: str | None = None
) -> tuple[str, str]:
    """Run a workflow up to its form; return the form-calls URL and server id."""
    client, engine, runner, registry = env
    async with AsyncSession(engine) as db:
        server = MCPServer(
            name="cmdb",
            transport=McpTransport.streamable_http,
            url="https://example.com/mcp",
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        )
        server_id = server.id
        db.add(server)
        await db.commit()
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    await add_template(
        client,
        wf["id"],
        tool_bindings=[
            {
                "mcpServerId": server_id,
                "toolName": "find_hosts",
                "callableFromForms": flagged,
            }
        ],
    )
    await publish_workflow(client, wf["id"])
    execution = assert_ok(
        await client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    base = f"/api/v1/workflow-executions/{execution['id']}"
    (task,) = assert_ok(await client.get(f"{base}/workflow-tasks"))
    assert task["toolBindings"][0]["callableFromForms"] is flagged
    sid = execution["sessionId"]
    agent = FormAgent(sid, execution["initiatorId"], task["id"], assignee=assignee)
    registry.get.return_value = agent
    await runner.run_turn(sid, DEFAULT_TEST_TENANT_ID)
    assert agent.results[0].get("status") == "in_progress", agent.results
    return f"{base}/sessions/{sid}/form-calls", server_id


def _check(server_id: str, **fields: Any) -> dict[str, Any]:
    """The body of a ``checkWithTool`` call asking whether a host name is free."""
    return {
        "toolCallId": "form-1",
        "function": "checkWithTool",
        "serverId": server_id,
        "toolName": "find_hosts",
        "arguments": {"name": "web-1"},
        "select": "/hosts",
        "validWhen": "falsy",
        **fields,
    }


async def test_a_check_reads_the_tools_answer_and_is_audited(
    runner_env: Env, mcp: FakeServer
) -> None:
    client, engine, *_ = runner_env
    url, server_id = await _open_form(runner_env)

    free = assert_ok(await client.post(url, json=_check(server_id)))
    mcp.result = {"hosts": ["web-1"]}
    taken = assert_ok(await client.post(url, json=_check(server_id)))

    assert (free["available"], free["valid"]) == (True, True)
    assert (taken["available"], taken["valid"]) == (True, False)
    assert mcp.calls == [("find_hosts", {"name": "web-1"})] * 2
    async with AsyncSession(engine) as db:
        assert len((await db.exec(select(MCPToolInvocation))).all()) == 2


async def test_options_come_from_the_tools_items(
    runner_env: Env, mcp: FakeServer
) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env)
    mcp.result = {"hosts": [{"id": "h1", "name": "Web"}, {"id": "h2"}]}

    body = _check(server_id, function="optionsFromTool", valueKey="id", labelKey="name")
    result = assert_ok(await client.post(url, json=body))

    assert result["options"] == [
        {"label": "Web", "value": "h1"},
        {"label": "h2", "value": "h2"},
    ]


@pytest.mark.parametrize("failure", ["error", "slow", "shape", "pointer", "forbidden"])
async def test_a_tool_that_gives_no_answer_is_reported_as_unavailable(
    runner_env: Env, mcp: FakeServer, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env)
    body = _check(server_id)
    if failure == "error":
        mcp.is_error = True
    elif failure == "slow":
        monkeypatch.setattr("infrastructure.form_calls.FORM_CALL_TIMEOUT_SECONDS", 0.01)
        mcp.delay = 5
    elif failure == "shape":
        body = _check(server_id, function="optionsFromTool", select=None)
    elif failure == "forbidden":  # A key the A2UI library refuses to follow.
        body = _check(server_id, select="/constructor")
    else:  # Not "nothing found", which this check would take for a free name.
        body = _check(server_id, select="/nowhere")

    result = assert_ok(await client.post(url, json=body))

    assert result == {"available": False, "valid": None, "options": None}


async def test_a_tool_the_design_did_not_open_to_forms_is_refused(
    runner_env: Env, mcp: FakeServer
) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env, flagged=False)

    assert_err(
        await client.post(url, json=_check(server_id)), "INVALID_SESSION_INPUT", 422
    )
    assert mcp.calls == []


async def test_an_approval_the_task_waits_for_holds_forms_too(
    runner_env: Env, mcp: FakeServer
) -> None:
    client, engine, *_ = runner_env
    url, server_id = await _open_form(runner_env)
    execution_id = url.split("/")[4]
    (task,) = assert_ok(
        await client.get(f"/api/v1/workflow-executions/{execution_id}/workflow-tasks")
    )
    await _insert_approval(engine, execution_id=execution_id, task_id=task["id"])

    result = assert_ok(await client.post(url, json=_check(server_id)))

    assert result["available"] is False
    assert mcp.calls == []


async def test_a_mocked_tool_answers_forms_too(
    runner_env: Env, mcp: FakeServer
) -> None:
    client, engine, *_ = runner_env
    url, server_id = await _open_form(runner_env)
    async with AsyncSession(engine) as db:
        run = await db.get(WorkflowExecution, url.split("/")[4])
        assert run is not None
        run.tool_mocks = [
            {
                "mcpServerId": server_id,
                "toolName": "find_hosts",
                "responses": [
                    {"kind": "text", "value": '{"hosts": ["web-1"]}'},
                    {"kind": "text", "value": '{"hosts": []}'},
                ],
            }
        ]
        db.add(run)
        await db.commit()

    # A form repeats its checks: each gets the same answer, and the agent's own
    # next call still gets the first response.
    body = _check(server_id, arguments={"port": "8080"})
    for _ in range(2):
        result = assert_ok(await client.post(url, json=body))
        assert (result["available"], result["valid"]) == (True, False)

    assert mcp.calls == []
    assert mcp.listings == 0
    async with AsyncSession(engine) as db:
        run = await db.get(WorkflowExecution, url.split("/")[4])
        assert run is not None and run.tool_mock_calls == {}


async def test_text_is_sent_as_the_type_the_tool_declares(
    runner_env: Env, mcp: FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env)
    mcp.properties = {"port": {"type": "integer"}, "name": {"type": "string"}}

    body = _check(server_id, arguments={"port": "8080", "name": "42"})
    assert assert_ok(await client.post(url, json=body))["available"] is True

    assert mcp.calls == [("find_hosts", {"port": 8080, "name": "42"})]

    # The schema is reused while it is fresh, then fetched again.
    assert_ok(await client.post(url, json=body))
    assert mcp.calls[1] == mcp.calls[0]
    assert mcp.listings == 1
    monkeypatch.setattr("infrastructure.form_calls.SCHEMA_TTL_SECONDS", 0)
    assert_ok(await client.post(url, json=body))
    assert mcp.listings == 2


@pytest.mark.parametrize(
    ("value", "schema", "expected"),
    [
        ("8080", {"type": "integer"}, 8080),
        ("8080.5", {"type": "integer"}, "8080.5"),
        ("1.5", {"type": "number"}, 1.5),
        ("7", {"anyOf": [{"type": "integer"}, {"type": "null"}]}, 7),
        ("7", {"type": ["integer", "string"]}, "7"),
        ("true", {"type": "boolean"}, True),
        ("true", {"type": "integer"}, "true"),
        ("NaN", {"type": "number"}, "NaN"),
        ("web", {"type": "integer"}, "web"),
        ("7", {}, "7"),
        ("7", None, "7"),
        (["1", "2"], {"type": "array", "items": {"type": "integer"}}, [1, 2]),
        ({"a": "1"}, {"properties": {"a": {"type": "integer"}}}, {"a": 1}),
    ],
)
def test_coerce(value: Any, schema: Any, expected: Any) -> None:
    result = coerce_to_schema(value, schema)
    assert result == expected and type(result) is type(expected)


async def test_only_an_open_form_may_call(runner_env: Env, mcp: FakeServer) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env)

    other = await client.post(url, json=_check(server_id, toolCallId="other"))
    assert_err(other, "INVALID_SESSION_INPUT", 422)

    answer = {"a2uiAction": {"toolCallId": "form-1", "content": '{"status":"action"}'}}
    assert_ok(
        await client.post(url.replace("form-calls", "input"), json=answer), status=202
    )
    submitted = await client.post(url, json=_check(server_id))
    assert_err(submitted, "SESSION_RUN_IN_PROGRESS", 409)
    assert mcp.calls == []


async def test_only_the_initiator_may_use_their_form(
    runner_env: Env, mcp: FakeServer
) -> None:
    client = runner_env[0]
    url, server_id = await _open_form(runner_env)

    refused = await client.post(
        url, json=_check(server_id), headers={"X-User-Id": "alice"}
    )

    assert_err(refused, "FORBIDDEN", 403)
    assert mcp.calls == []


async def test_a_form_addressed_to_someone_is_theirs_alone(
    runner_env: Env, mcp: FakeServer
) -> None:
    client, engine, *_ = runner_env
    await seed_users(engine, ("dan",), roles=())
    url, server_id = await _open_form(runner_env, assignee="dan")

    theirs = await client.post(url, json=_check(server_id), headers=DAN)
    initiators = await client.post(url, json=_check(server_id))

    assert assert_ok(theirs)["valid"] is True
    assert_err(initiators, "FORBIDDEN", 403)


async def test_a_tool_that_asks_questions_cannot_be_opened_to_forms(
    runner_env: Env,
) -> None:
    client = runner_env[0]
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    response = await client.post(
        "/api/v1/workflow-task-templates",
        json={
            "workflowId": wf["id"],
            "title": "T",
            "toolBindings": [
                {
                    "mcpServerId": "s",
                    "toolName": "t",
                    "elicits": True,
                    "callableFromForms": True,
                }
            ],
        },
    )
    assert response.status_code == 422


def test_options_drop_duplicates_and_items_without_a_value() -> None:
    options = _options(["a", "a", "", None, {"id": 1}, {"other": 2}], "id", None)
    assert [(o.label, o.value) for o in options] == [("a", "a"), ("1", "1")]
