"""Integration tests for a workflow's design session.

The design session is the ADK session named by ``Workflow.session_id``, keyed
by the workflow's ``created_by``. Its history is served from
``/workflows/{id}/messages``; input is queued with ``POST
/workflows/{id}/input``, and the session runner runs the turn on the server.
It is shared by every ``developer`` in the tenant, so these tests also cover
who may enter and how each message is attributed to its real sender. Turns are
driven by calling :meth:`services.session_runner.SessionRunner.run_turn`
directly, with a scripted stand-in for the ADK agent.
"""

import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any
from unittest.mock import MagicMock

import pytest
from ag_ui.core import (
    EventType,
    RunAgentInput,
    RunFinishedEvent,
    RunStartedEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
    ToolMessage,
    UserMessage,
)
from google.adk.events.event import Event
from google.adk.sessions import InMemorySessionService
from google.genai import types
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel.ext.asyncio.session import AsyncSession

from dependencies.context import APP_NAME
from infrastructure.agent import AgentKind, tenant_app_name
from infrastructure.llm_settings import DEFAULT_LLM_MODEL, ResolvedLlm
from infrastructure.workflow_task_tools import ACTING_USER_STATE_KEY
from models.execution_session import (
    ExecutionSession,
    ExecutionSessionKind,
    ExecutionSessionStatus,
)
from repositories.tenant_bootstrap import resolve_workflow_execution_tenant
from services.session_inputs import DESIGN_RECOVERY_PROMPT
from services.session_runner import SessionRunner
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID
from tests._workflow import create_skill, generate_workflow, seed_design_transcript
from tests.conftest import FAKE_COMMIT_SHA

#: Called with each turn's input; may append to the ADK session, like a real run.
OnRun = Callable[[RunAgentInput], Awaitable[None]]


class ScriptedAgent:
    """Stands in for an ADKAgent: records each turn's input and replays a script."""

    def __init__(self, script: list[Any] | None = None, on_run: OnRun | None = None):
        self.script = script
        self.on_run = on_run
        self.inputs: list[RunAgentInput] = []

    async def run(self, input_data: RunAgentInput) -> AsyncGenerator[Any, None]:
        self.inputs.append(input_data)
        if self.on_run is not None:
            await self.on_run(input_data)
        for event in self.script if self.script is not None else _finished():
            yield event


def _finished() -> list[Any]:
    return [
        RunStartedEvent(type=EventType.RUN_STARTED, thread_id="t", run_id="r"),
        RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="t", run_id="r"),
    ]


def _draws_a_form(call_id: str = "tc-1") -> list[Any]:
    """A turn that ends with an open ``render_a2ui`` call."""
    return [
        RunStartedEvent(type=EventType.RUN_STARTED, thread_id="t", run_id="r"),
        ToolCallStartEvent(
            type=EventType.TOOL_CALL_START,
            tool_call_id=call_id,
            tool_call_name="render_a2ui",
        ),
        ToolCallArgsEvent(
            type=EventType.TOOL_CALL_ARGS,
            tool_call_id=call_id,
            delta=json.dumps({"surfaceId": "s-1"}),
        ),
        ToolCallEndEvent(type=EventType.TOOL_CALL_END, tool_call_id=call_id),
        RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="t", run_id="r"),
    ]


@pytest.fixture()
def runner_env(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
    mock_agent_registry: MagicMock,
    mock_skill_manager: MagicMock,
    real_session_service: InMemorySessionService,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock]:
    """The API client, its engine, a runner over the same database, and the agent registry."""
    client, engine = workflow_client_with_engine
    monkeypatch.setattr("infrastructure.database.engine", engine)
    runner = SessionRunner(
        registry=mock_agent_registry,
        skills_store=mock_skill_manager,
        session_service=real_session_service,
        app_name=APP_NAME,
    )
    return client, engine, runner, mock_agent_registry


async def _design_session(client: AsyncClient) -> tuple[Any, Any]:
    """Generate a workflow and return ``(skill, workflow)``."""
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    return skill, wf


async def _row(engine: AsyncEngine, session_id: str) -> ExecutionSession:
    async with AsyncSession(engine) as db:
        row = await db.get(ExecutionSession, session_id)
    assert row is not None
    return row


def _appends(
    session_service: InMemorySessionService, wf: dict[str, Any], text: str
) -> OnRun:
    """A run that appends a user message to the shared, owner-keyed ADK session."""

    async def on_run(_input: RunAgentInput) -> None:
        key = {
            "app_name": tenant_app_name(APP_NAME, DEFAULT_TEST_TENANT_ID),
            "user_id": wf["createdBy"],
            "session_id": wf["sessionId"],
        }
        session = await session_service.get_session(
            **key
        ) or await session_service.create_session(**key)
        await session_service.append_event(
            session,
            Event(
                author="user",
                content=types.Content(role="user", parts=[types.Part(text=text)]),
            ),
        )

    return on_run


# ---------- the design session's fields on the workflow ----------


async def test_workflow_carries_its_design_session(
    workflow_client: AsyncClient,
) -> None:
    """The generated workflow names the chat it is designed in and its pinned revision."""
    skill, wf = await _design_session(workflow_client)
    assert wf["agentSkillId"] == skill["id"]
    assert wf["agentSkillCommitSha"] == FAKE_COMMIT_SHA
    assert wf["sessionId"]

    fetched = assert_ok(await workflow_client.get(f"/api/v1/workflows/{wf['id']}"))
    assert fetched["sessionId"] == wf["sessionId"]
    assert fetched["agentSkillCommitSha"] == FAKE_COMMIT_SHA


# ---------- GET /workflows/{id}/messages ----------


async def test_design_session_messages_empty_before_first_run(
    workflow_client: AsyncClient,
) -> None:
    _skill, wf = await _design_session(workflow_client)
    history = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf['id']}/messages")
    )
    assert history == {"messages": [], "streamCursor": 0, "running": False}


async def test_design_session_messages_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.get("/api/v1/workflows/nonexistent/messages")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_design_session_messages_shared_across_developers(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
) -> None:
    """Another developer in the tenant reads the owner's conversation, not an empty one."""
    _skill, wf = await _design_session(workflow_client)
    await seed_design_transcript(
        workflow_client, real_session_service, wf["id"], text="hello from owner"
    )

    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/messages",
        headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
    )
    messages = assert_ok(response)["messages"]
    assert [m["content"] for m in messages] == ["hello from owner"]
    # The generation run writes no attribution row, so the UI falls back to
    # the workflow's creator.
    assert messages[0]["senderUserId"] is None
    # A design session edits task templates, never status-ful tasks, so this is
    # always null -- but it is emitted so the payload matches a workflow session.
    assert messages[0]["workflowTaskId"] is None


async def test_design_session_messages_forbidden_without_developer_role(
    workflow_client: AsyncClient,
) -> None:
    """Designing is developer work: a requester may not enter the chat."""
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/messages",
        headers={"X-User-Id": "alice", "X-User-Roles": "requester"},
    )
    assert_err(response, code="FORBIDDEN", status=403)


async def test_design_session_messages_allowed_for_reviewer(
    workflow_client: AsyncClient,
) -> None:
    """A reviewer reads the design chat too, to review before publishing."""
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/messages",
        headers={"X-User-Id": "alice", "X-User-Roles": "reviewer"},
    )
    assert_ok(response)


async def test_design_session_messages_allowed_for_super_admin(
    workflow_client: AsyncClient,
) -> None:
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/messages",
        headers={"X-User-Id": "alice", "X-User-Roles": "super_admin"},
    )
    assert_ok(response)


async def test_design_session_messages_allowed_for_creator_without_role(
    workflow_client: AsyncClient,
) -> None:
    """The creator keeps access to their own chat even if their role is revoked."""
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/messages",
        headers={"X-User-Id": wf["createdBy"], "X-User-Roles": ""},
    )
    assert_ok(response)


# ---------- POST /workflows/{id}/input ----------


async def test_input_queues_a_turn_for_the_server(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """Sending queues the message on the design session; the history shows it pending."""
    client, engine, _runner, _registry = runner_env
    _skill, wf = await _design_session(client)

    session = assert_ok(
        await client.post(
            f"/api/v1/workflows/{wf['id']}/input",
            json={"message": "  add a review step  "},
            headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
        ),
        status=202,
    )
    assert session["status"] == "queued"
    assert session["kind"] == "design"
    assert session["workflowId"] == wf["id"]
    row = await _row(engine, wf["sessionId"])
    assert row.pending_input is not None
    assert row.pending_input["text"] == "add a review step"
    assert row.pending_input["sender_id"] == "alice"
    assert row.pending_input["acting_user_id"] == "alice"

    history = assert_ok(await client.get(f"/api/v1/workflows/{wf['id']}/messages"))
    assert history["running"] is True
    assert [m["content"] for m in history["messages"]] == ["add a review step"]
    assert history["messages"][0]["senderUserId"] == "alice"


async def test_input_is_refused_while_a_turn_is_queued(
    workflow_client: AsyncClient,
) -> None:
    """Two developers sending at once: the second waits for the first turn."""
    _skill, wf = await _design_session(workflow_client)
    url = f"/api/v1/workflows/{wf['id']}/input"
    assert_ok(await workflow_client.post(url, json={"message": "one"}), status=202)
    busy = await workflow_client.post(
        url,
        json={"message": "two"},
        headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
    )
    assert_err(busy, code="SESSION_RUN_IN_PROGRESS", status=409)


async def test_input_rejects_an_empty_message(workflow_client: AsyncClient) -> None:
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/input", json={"message": "   "}
    )
    assert_err(response, code="INVALID_SESSION_INPUT", status=422)


async def test_input_rejects_an_answer_to_a_form_nobody_asked(
    workflow_client: AsyncClient,
) -> None:
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/input",
        json={"a2uiAction": {"toolCallId": "tc-9", "content": "x"}},
    )
    assert_err(response, code="INVALID_SESSION_INPUT", status=422)


async def test_input_allowed_for_other_developer(workflow_client: AsyncClient) -> None:
    """Any developer in the tenant may drive the shared design chat."""
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/input",
        json={"message": "hi"},
        headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
    )
    assert_ok(response, status=202)


async def test_input_forbidden_without_developer_role(
    workflow_client: AsyncClient,
) -> None:
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/input",
        json={"message": "hi"},
        headers={"X-User-Id": "alice", "X-User-Roles": "requester"},
    )
    assert_err(response, code="FORBIDDEN", status=403)


async def test_input_forbidden_for_reviewer(workflow_client: AsyncClient) -> None:
    """A reviewer may read the design chat but not drive it -- that stays edit work."""
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/input",
        json={"message": "hi"},
        headers={"X-User-Id": "alice", "X-User-Roles": "reviewer"},
    )
    assert_err(response, code="FORBIDDEN", status=403)


async def test_input_unknown_id_returns_404(workflow_client: AsyncClient) -> None:
    response = await workflow_client.post(
        "/api/v1/workflows/nonexistent/input", json={"message": "hi"}
    )
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- GET /workflows/{id}/stream ----------


async def test_stream_forbidden_without_developer_or_reviewer_role(
    workflow_client: AsyncClient,
) -> None:
    _skill, wf = await _design_session(workflow_client)
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}/stream",
        headers={"X-User-Id": "alice", "X-User-Roles": "requester"},
    )
    assert_err(response, code="FORBIDDEN", status=403)


async def test_stream_unknown_id_returns_404(workflow_client: AsyncClient) -> None:
    response = await workflow_client.get("/api/v1/workflows/nonexistent/stream")
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- turns run by the server ----------


async def test_a_turn_runs_the_design_agent_as_its_sender(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """The interactive design agent, pinned to the workflow's revision, acts for the sender.

    ``forwarded_props['userId']`` stays pinned to the workflow's ``created_by``
    (the session's owner, shared by every developer), while the acting user is
    whoever sent the input, so the design tools see only what they may see.
    """
    client, engine, runner, registry = runner_env
    skill, wf = await _design_session(client)
    agent = ScriptedAgent()
    registry.get.return_value = agent
    assert_ok(
        await client.post(
            f"/api/v1/workflows/{wf['id']}/input",
            json={"message": "add a review step"},
            headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
        ),
        status=202,
    )

    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)

    registry.get.assert_called_with(
        skill["id"],
        FAKE_COMMIT_SHA,
        registry.get.call_args.args[2],
        tenant_id=DEFAULT_TEST_TENANT_ID,
        llm=ResolvedLlm(DEFAULT_LLM_MODEL),
        kind=AgentKind.design,
    )
    (sent,) = agent.inputs
    assert sent.thread_id == wf["sessionId"]
    assert [m.content for m in sent.messages if isinstance(m, UserMessage)] == [
        "add a review step"
    ]
    assert (sent.forwarded_props or {})["userId"] == wf["createdBy"]
    assert (sent.state or {})[ACTING_USER_STATE_KEY] == "alice"
    # A design agent draws forms but asks for no approvals.
    assert {t.name for t in sent.tools or []} == {"render_a2ui"}
    row = await _row(engine, wf["sessionId"])
    assert row.status is ExecutionSessionStatus.idle
    assert row.pending_input is None


async def test_a_turn_attributes_only_what_it_appended(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
    real_session_service: InMemorySessionService,
) -> None:
    """The sender is recorded on the turn's messages, not on the history it found."""
    client, _engine, runner, registry = runner_env
    _skill, wf = await _design_session(client)
    await seed_design_transcript(
        client, real_session_service, wf["id"], text="from the generation run"
    )
    registry.get.return_value = ScriptedAgent(
        on_run=_appends(real_session_service, wf, "hi from alice")
    )
    assert_ok(
        await client.post(
            f"/api/v1/workflows/{wf['id']}/input",
            json={"message": "hi from alice"},
            headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
        ),
        status=202,
    )

    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)

    history = assert_ok(await client.get(f"/api/v1/workflows/{wf['id']}/messages"))
    assert history["running"] is False
    assert [m["content"] for m in history["messages"]] == [
        "from the generation run",
        "hi from alice",
    ]
    assert [m["senderUserId"] for m in history["messages"]] == [None, "alice"]


async def test_a_form_waits_for_its_answer(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """A turn that draws a form leaves the session waiting; the answer resumes it."""
    client, engine, runner, registry = runner_env
    _skill, wf = await _design_session(client)
    url = f"/api/v1/workflows/{wf['id']}/input"
    registry.get.return_value = ScriptedAgent(_draws_a_form("tc-1"))
    assert_ok(await client.post(url, json={"message": "ask me"}), status=202)
    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)
    row = await _row(engine, wf["sessionId"])
    assert row.status is ExecutionSessionStatus.waiting_for_input
    assert [c["tool_call_id"] for c in row.waiting_on] == ["tc-1"]

    agent = ScriptedAgent()
    registry.get.return_value = agent
    assert_ok(
        await client.post(
            url, json={"a2uiAction": {"toolCallId": "tc-1", "content": "submitted"}}
        ),
        status=202,
    )
    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)

    (sent,) = agent.inputs
    results = [m for m in sent.messages if isinstance(m, ToolMessage)]
    assert [(m.tool_call_id, m.content) for m in results] == [("tc-1", "submitted")]
    row = await _row(engine, wf["sessionId"])
    assert row.status is ExecutionSessionStatus.idle
    assert row.waiting_on == []


async def test_a_turn_cut_off_resumes_as_its_sender_with_its_answer(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """Recovery keeps the sender's authority -- the owner may see more -- and the answer."""
    client, engine, runner, registry = runner_env
    _skill, wf = await _design_session(client)
    url = f"/api/v1/workflows/{wf['id']}/input"
    registry.get.return_value = ScriptedAgent(_draws_a_form("tc-1"))
    assert_ok(await client.post(url, json={"message": "ask me"}), status=202)
    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)
    assert_ok(
        await client.post(
            url,
            json={"a2uiAction": {"toolCallId": "tc-1", "content": "submitted"}},
            headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
        ),
        status=202,
    )
    async with AsyncSession(engine) as db:
        row = await db.get(ExecutionSession, wf["sessionId"])
        assert row is not None
        row.status = ExecutionSessionStatus.running  # its process died mid-turn
        db.add(row)
        await db.commit()
    agent = ScriptedAgent()
    registry.get.return_value = agent

    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)

    (sent,) = agent.inputs
    results = [m for m in sent.messages if isinstance(m, ToolMessage)]
    assert [(m.tool_call_id, m.content) for m in results] == [("tc-1", "submitted")]
    assert [m.content for m in sent.messages if isinstance(m, UserMessage)] == [
        DESIGN_RECOVERY_PROMPT
    ]
    assert (sent.state or {})[ACTING_USER_STATE_KEY] == "alice"


async def test_a_cut_off_turn_keeps_its_sender_on_its_message(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
    real_session_service: InMemorySessionService,
) -> None:
    """The message a cut-off turn persisted is still its sender's; the recovery prompt is nobody's."""
    client, engine, runner, registry = runner_env
    _skill, wf = await _design_session(client)
    assert_ok(
        await client.post(
            f"/api/v1/workflows/{wf['id']}/input",
            json={"message": "rename it"},
            headers={"X-User-Id": "alice", "X-User-Roles": "developer"},
        ),
        status=202,
    )
    # The turn persisted the message, then its process died.
    await _appends(real_session_service, wf, "rename it")(None)  # type: ignore[arg-type]
    async with AsyncSession(engine) as db:
        row = await db.get(ExecutionSession, wf["sessionId"])
        assert row is not None
        row.status = ExecutionSessionStatus.running
        row.active_run_id = "cut-off-run"
        row.run_event_index = 0
        db.add(row)
        await db.commit()
    registry.get.return_value = ScriptedAgent(
        on_run=_appends(real_session_service, wf, DESIGN_RECOVERY_PROMPT)
    )

    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)

    history = assert_ok(await client.get(f"/api/v1/workflows/{wf['id']}/messages"))
    assert [(m["content"], m["senderUserId"]) for m in history["messages"]] == [
        ("rename it", "alice"),
        (DESIGN_RECOVERY_PROMPT, None),
    ]


async def test_a_failed_turn_leaves_the_session_in_error_and_takes_input(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """A turn that never finished is an error, which the next message clears."""
    client, engine, runner, registry = runner_env
    _skill, wf = await _design_session(client)
    url = f"/api/v1/workflows/{wf['id']}/input"
    registry.get.return_value = ScriptedAgent(script=[])
    assert_ok(await client.post(url, json={"message": "hi"}), status=202)
    await runner.run_turn(wf["sessionId"], DEFAULT_TEST_TENANT_ID)
    assert (await _row(engine, wf["sessionId"])).status is ExecutionSessionStatus.error

    assert_ok(await client.post(url, json={"message": "again"}), status=202)


async def test_a_design_session_is_not_mistaken_for_a_run(
    runner_env: tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock],
) -> None:
    """Execution-side tools must not resolve a design session to a run."""
    client, engine, _runner, _registry = runner_env
    _skill, wf = await _design_session(client)
    assert_ok(
        await client.post(
            f"/api/v1/workflows/{wf['id']}/input", json={"message": "hi"}
        ),
        status=202,
    )
    assert (await _row(engine, wf["sessionId"])).kind is ExecutionSessionKind.design

    async with AsyncSession(engine) as db:
        assert await resolve_workflow_execution_tenant(db, wf["sessionId"]) is None
