"""Tests for input requests: a run asking someone other than its initiator for input.

They cover the whole path on one database: the ``request_input`` agent tool,
the pairing of the form with the request when the turn settles, who may read
the run and answer, and the turn the answer resumes. Turns are driven with the
scripted agent of :mod:`tests.test_session_runner`; here an agent's script may
also call the real tool, since the request has to be made *during* the turn.
"""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from ag_ui.core import (
    EventType,
    RunAgentInput,
    RunErrorEvent,
    ToolMessage,
    UserMessage,
)
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.approval_tools import list_user_groups, list_users
from infrastructure.input_request_tools import request_input
from infrastructure.workflow_task_tools import ACTING_USER_STATE_KEY
from models.execution_session import ExecutionSession, ExecutionSessionStatus
from models.input_request import InputRequest, InputRequestStatus
from models.notification import Notification, NotificationType
from models.tag import Tag, TagColor, WorkflowExecutionTag
from models.user import User
from models.user_group import UserGroup, UserGroupMember
from models.workflow_execution import WorkflowExecution
from repositories.execution_session import SqlExecutionSessionRepository
from repositories.input_request import SqlInputRequestRepository
from services.session_runner import SessionRunner
from tests._a2ui import form_call, form_turn
from tests._engine import make_sqlite_file_engine, pg_url
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_users
from tests.test_session_runner import (
    ScriptedAgent,
    _execute,
    _finished,
    _session,
    runner_env,
)

__all__ = ["runner_env"]  # the fixture, used by name

Env = tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock]

#: Holds no role at all: being asked for input takes none.
DAN = {"X-User-Id": "dan", "X-User-Roles": ""}
#: Another role-less user; in tests with a group, its second member.
ERIN = {"X-User-Id": "erin", "X-User-Roles": ""}

ANSWER = '{"status": "action", "values": {"code": "B-42"}}'


def _ctx(session_id: str, user_id: str = "owner", acting: str | None = None) -> Any:
    """Build a fake ToolContext for a tool called from ``session_id``."""
    state = {ACTING_USER_STATE_KEY: acting} if acting else None
    return SimpleNamespace(
        session=SimpleNamespace(id=session_id), user_id=user_id, state=state
    )


class AskingAgent(ScriptedAgent):
    """Calls ``request_input`` for real on its first turn, then replays scripts."""

    def __init__(self, execution: dict[str, Any], *scripts: list[Any], **ask: Any):
        super().__init__(*scripts)
        self._execution = execution
        self._ask: dict[str, Any] | None = ask
        self.result: dict[str, Any] = {}

    async def run(self, input_data: RunAgentInput) -> AsyncGenerator[Any, None]:
        if self._ask is not None:
            ask, self._ask = self._ask, None
            self.result = await request_input(
                "Budget code",
                _ctx(self._execution["sessionId"], self._execution["initiatorId"]),
                **ask,
            )
        async for event in super().run(input_data):
            yield event


async def _seed_people(engine: AsyncEngine) -> None:
    """Seed the role-less users the runs in these tests ask."""
    await seed_users(engine, ("dan", "erin"), roles=())


async def _seed_group(engine: AsyncEngine, *members: str) -> str:
    """Seed a role-less group of ``members`` and return its id."""
    async with AsyncSession(engine) as db:
        db.add(
            UserGroup(
                id="finance",
                tenant_id=DEFAULT_TEST_TENANT_ID,
                name="Finance",
                roles=[],
                created_by="owner",
                updated_by="owner",
            )
        )
        await db.commit()
        for member in members:
            db.add(UserGroupMember(group_id="finance", user_id=member))
        await db.commit()
    return "finance"


async def _requests(engine: AsyncEngine) -> list[InputRequest]:
    async with AsyncSession(engine, expire_on_commit=False) as db:
        return list((await db.exec(select(InputRequest))).all())


async def _notified(engine: AsyncEngine) -> list[str]:
    """Return who was notified of a request for input, once per notification."""
    async with AsyncSession(engine) as db:
        notes = (await db.exec(select(Notification))).all()
    return [n.user_id for n in notes if n.type is NotificationType.input_request]


async def _asked(env: Env, *scripts: list[Any], **ask: Any) -> dict[str, Any]:
    """Run a turn that asks for input (``dan``'s by default) and shows its form."""
    client, engine, runner, registry = env
    await _seed_people(engine)
    execution = await _execute(client)
    agent = AskingAgent(
        execution,
        form_turn(form_call("form-1")),
        *scripts,
        **(ask or {"assignee": "dan"}),
    )
    registry.get.return_value = agent
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)
    assert "error" not in agent.result, agent.result
    return execution


def _url(execution: dict[str, Any], leaf: str = "", session_id: str = "") -> str:
    session = session_id or execution["sessionId"]
    return f"/api/v1/workflow-executions/{execution['id']}/sessions/{session}/{leaf}"


def _submit(call_id: str = "form-1", **extra: Any) -> dict[str, Any]:
    return {"a2uiAction": {"toolCallId": call_id, "content": ANSWER, **extra}}


# ---------- asking, and being able to answer ----------


async def test_the_person_asked_answers_and_the_run_resumes_as_its_initiator(
    runner_env: Env,
) -> None:
    client, engine, runner, registry = runner_env
    execution = await _asked(runner_env)

    paused = await _session(engine, execution["sessionId"])
    assert paused.status is ExecutionSessionStatus.waiting_for_answer
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.pending
    assert request.tool_call_id == "form-1"
    async with AsyncSession(engine) as db:
        notes = (await db.exec(select(Notification))).all()
    assert [(n.user_id, n.type, n.title) for n in notes] == [
        ("dan", NotificationType.input_request, "Budget code")
    ]

    answered = assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    assert answered["status"] == "queued"
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.answered
    assert request.answered_by == "dan"
    assert request.answered_at is not None

    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)
    resumed = registry.get.return_value.inputs[-1]
    results = [m for m in resumed.messages if isinstance(m, ToolMessage)]
    assert [(r.tool_call_id, r.content) for r in results] == [("form-1", ANSWER)]
    # The answer is dan's, but the work that follows it is the initiator's.
    assert (resumed.state or {})["temp:actingUserId"] == execution["initiatorId"]


async def test_the_answer_is_credited_to_whoever_gave_it(runner_env: Env) -> None:
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    row = await _session(engine, execution["sessionId"])
    assert row.pending_input is not None
    assert row.pending_input["sender_id"] == "dan"
    assert row.pending_input["acting_user_id"] is None


async def test_an_answer_to_a_session_resumed_meanwhile_is_refused_whole(
    runner_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request stays open, so the answer can be given again."""
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    close = SqlInputRequestRepository.close

    async def _close_as_the_session_resumes(
        self: SqlInputRequestRepository, *args: Any, **kwargs: Any
    ) -> bool:
        closed = await close(self, *args, **kwargs)
        await self._db.exec(
            update(ExecutionSession)
            .where(col(ExecutionSession.id) == execution["sessionId"])
            .values(status=ExecutionSessionStatus.running)
        )
        return closed

    with monkeypatch.context() as patched:
        patched.setattr(
            SqlInputRequestRepository, "close", _close_as_the_session_resumes
        )
        refused = await client.post(
            _url(execution, "input"), json=_submit(), headers=DAN
        )
    assert_err(refused, "SESSION_RUN_IN_PROGRESS", 409)
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.pending

    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )


async def test_declining_tells_the_agent_why(runner_env: Env) -> None:
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)

    blank = await client.post(
        _url(execution, "input"),
        json={"a2uiAction": {"toolCallId": "form-1", "content": " ", "declined": True}},
        headers=DAN,
    )
    assert_err(blank, "INVALID_SESSION_INPUT", 422)

    assert_ok(
        await client.post(
            _url(execution, "input"),
            json={
                "a2uiAction": {
                    "toolCallId": "form-1",
                    "content": "Ask Erin, she owns the budget",
                    "declined": True,
                }
            },
            headers=DAN,
        ),
        status=202,
    )
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.declined
    row = await _session(engine, execution["sessionId"])
    assert row.pending_input is not None
    assert json.loads(row.pending_input["content"]) == {
        "status": "declined",
        "reason": "Ask Erin, she owns the budget",
    }


async def test_an_ordinary_form_cannot_be_declined(runner_env: Env) -> None:
    client, _engine, runner, registry = runner_env
    execution = await _execute(client)
    registry.get.return_value = ScriptedAgent(form_turn(form_call("form-1")))
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)

    response = await client.post(
        _url(execution, "input"),
        json=_submit(declined=True),
        headers={"X-User-Id": execution["initiatorId"]},
    )
    assert_err(response, "INVALID_SESSION_INPUT", 422)


async def test_the_first_answer_from_a_group_settles_it(runner_env: Env) -> None:
    client, engine, _runner, _registry = runner_env
    await _seed_people(engine)
    group = await _seed_group(engine, "dan", "erin")
    execution = await _asked(runner_env, assignee_group_id=group)
    async with AsyncSession(engine) as db:
        notified = {n.user_id for n in (await db.exec(select(Notification))).all()}
    assert notified == {"dan", "erin"}

    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=ERIN),
        status=202,
    )
    late = await client.post(_url(execution, "input"), json=_submit(), headers=DAN)
    assert late.status_code in (403, 409, 422)
    (request,) = await _requests(engine)
    assert request.answered_by == "erin"


async def test_nobody_else_may_answer(runner_env: Env) -> None:
    """Not the initiator, not a super admin, not a stranger."""
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    for headers in (
        {"X-User-Id": execution["initiatorId"], "X-User-Roles": ""},
        {"X-User-Id": "alice", "X-User-Roles": "super_admin"},
        ERIN,
    ):
        response = await client.post(
            _url(execution, "input"), json=_submit(), headers=headers
        )
        assert_err(response, "FORBIDDEN", 403)
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.pending


async def test_only_the_request_s_own_form_is_accepted(runner_env: Env) -> None:
    client, _engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    response = await client.post(
        _url(execution, "input"), json=_submit("another-form"), headers=DAN
    )
    assert_err(response, "INVALID_SESSION_INPUT", 422)


async def test_an_answer_that_could_not_be_queued_can_be_given_again(
    runner_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing the request and queueing the answer land together, or not at all."""
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)

    async def lost(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("connection lost")

    with monkeypatch.context() as broken:
        broken.setattr(SqlExecutionSessionRepository, "queue_input", lost)
        with pytest.raises(RuntimeError, match="connection lost"):
            await client.post(_url(execution, "input"), json=_submit(), headers=DAN)
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.pending

    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.answered


# ---------- what being asked opens, and what it does not ----------


async def test_the_person_asked_reads_the_run_but_cannot_drive_it(
    runner_env: Env,
) -> None:
    client, engine, runner, registry = runner_env
    execution = await _asked(runner_env)
    base = f"/api/v1/workflow-executions/{execution['id']}"

    for path in ("", "/sessions", "/workflow-tasks", "/input-requests"):
        assert_ok(await client.get(f"{base}{path}", headers=DAN))
        assert_err(await client.get(f"{base}{path}", headers=ERIN), "FORBIDDEN", 403)
    assert_ok(await client.get(_url(execution, "messages"), headers=DAN))
    listed = assert_ok(await client.get("/api/v1/workflow-executions", headers=DAN))
    assert [e["id"] for e in listed] == [execution["id"]]
    assert (
        assert_ok(await client.get("/api/v1/workflow-executions", headers=ERIN)) == []
    )

    # While waiting, and once the run has moved on, its chat takes no message
    # or file from them, and its tasks no change.
    tasks = assert_ok(await client.get(f"{base}/workflow-tasks", headers=DAN))

    async def _refused() -> None:
        message = await client.post(
            _url(execution, "input"), json={"message": "hi"}, headers=DAN
        )
        assert_err(message, "FORBIDDEN", 403)
        upload = await client.post(
            f"{base}/files", files={"file": ("a.txt", b"x")}, headers=DAN
        )
        assert_err(upload, "FORBIDDEN", 403)
        task = await client.patch(
            f"/api/v1/workflow-tasks/{tasks[0]['id']}",
            json={"status": "skipped"},
            headers=DAN,
        )
        assert_err(task, "FORBIDDEN", 403)

    await _refused()
    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)
    await _refused()


async def test_a_message_while_waiting_does_not_discard_the_form(
    runner_env: Env,
) -> None:
    """The initiator's message must not resume the session past the open form."""
    client, engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    response = await client.post(
        _url(execution, "input"),
        json={"message": "never mind"},
        headers={"X-User-Id": execution["initiatorId"]},
    )
    assert_err(response, "INVALID_SESSION_INPUT", 422)
    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.waiting_for_answer
    )


# ---------- consultations ----------


async def test_the_person_asked_may_consult_until_they_answer(runner_env: Env) -> None:
    client, engine, runner, registry = runner_env
    execution = await _asked(runner_env)

    stranger = await client.post(
        _url(execution, "consultation"), json={"message": "hi"}, headers=ERIN
    )
    assert_err(stranger, "FORBIDDEN", 403)

    consultation = assert_ok(
        await client.post(
            _url(execution, "consultation"),
            json={"message": "What is it for?"},
            headers=DAN,
        ),
        status=202,
    )
    agent = ScriptedAgent()
    registry.get.return_value = agent
    await runner.run_turn(consultation["id"], DEFAULT_TEST_TENANT_ID)
    assert [
        m.content for m in agent.inputs[0].messages if isinstance(m, UserMessage)
    ] == ["What is it for?"]
    assert (agent.inputs[0].state or {})["temp:actingUserId"] == "dan"
    assert (await _session(engine, consultation["id"])).status is (
        ExecutionSessionStatus.idle
    )
    # A follow-up goes to the consultation itself.
    assert_ok(
        await client.post(
            _url(execution, "input", consultation["id"]),
            json={"message": "And which year?"},
            headers=DAN,
        ),
        status=202,
    )
    await runner.run_turn(consultation["id"], DEFAULT_TEST_TENANT_ID)
    # Its agent cannot ask anybody else.
    refused = await request_input("X", _ctx(consultation["id"]), assignee="erin")
    assert "consultation session" in refused["error"]

    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    assert (await _session(engine, consultation["id"])).status is (
        ExecutionSessionStatus.done
    )
    late = await client.post(
        _url(execution, "input", consultation["id"]),
        json={"message": "one more"},
        headers=DAN,
    )
    assert late.status_code in (403, 422)


@pytest.mark.parametrize(
    ("destination", "name"),
    [({"assignee": "dan"}, "Dan"), ({"assignee_group_id": "finance"}, "Finance")],
)
async def test_a_consultation_is_told_what_was_asked_and_of_whom(
    runner_env: Env, destination: dict[str, str], name: str
) -> None:
    """The copied history may stop before the request, so it is given as context."""
    client, engine, runner, registry = runner_env
    await _seed_people(engine)
    await _seed_group(engine, "dan")
    execution = await _asked(
        runner_env, description="For the Q3 travel report", **destination
    )
    consultation = assert_ok(
        await client.post(
            _url(execution, "consultation"),
            json={"message": "What is it for?"},
            headers=DAN,
        ),
        status=202,
    )
    agent = ScriptedAgent()
    registry.get.return_value = agent
    await runner.run_turn(consultation["id"], DEFAULT_TEST_TENANT_ID)

    (told,) = [
        c.value
        for c in agent.inputs[0].context or []
        if c.description == "Input request"
    ]
    assert "Budget code" in told
    assert "For the Q3 travel report" in told
    assert name in told


# ---------- pairing the form with the request ----------


async def test_a_rewritten_form_is_the_one_paired_with_the_request(
    runner_env: Env,
) -> None:
    """A form the agent had to write again keeps the request it was drawn for."""
    _client, engine, runner, registry = runner_env
    await _seed_people(engine)
    execution = await _execute(_client)
    registry.get.return_value = AskingAgent(
        execution,
        form_turn(form_call("broken", broken=True)),
        form_turn(form_call("form-2")),
        assignee="dan",
    )
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)

    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.pending
    assert request.tool_call_id == "form-2"
    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.waiting_for_answer
    )


async def test_a_request_without_a_form_is_cancelled(runner_env: Env) -> None:
    """It must not be taken for the request behind a later, ordinary form."""
    client, engine, runner, registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    agent = AskingAgent(
        execution, _finished(), form_turn(form_call("form-2")), assignee="dan"
    )
    registry.get.return_value = agent
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)

    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.cancelled
    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.idle
    )

    initiator = {"X-User-Id": execution["initiatorId"]}
    assert_ok(
        await client.post(
            _url(execution, "input"), json={"message": "go on"}, headers=initiator
        ),
        status=202,
    )
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)
    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.waiting_for_input
    )
    assert_ok(
        await client.post(
            _url(execution, "input"), json=_submit("form-2"), headers=initiator
        ),
        status=202,
    )


async def test_a_failed_turn_cancels_its_request(runner_env: Env) -> None:
    client, engine, runner, registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    failing = [
        *form_turn(form_call("form-1"))[:-1],
        RunErrorEvent(type=EventType.RUN_ERROR, message="boom"),
    ]
    registry.get.return_value = AskingAgent(execution, failing, assignee="dan")
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)

    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.cancelled
    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.error
    )


async def test_asking_again_while_a_request_is_open_is_refused(
    runner_env: Env,
) -> None:
    """The first stands, and the agent is told whose it is; nobody else hears."""
    client, engine, _runner, _registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    ctx = _ctx(execution["sessionId"], execution["initiatorId"])
    await request_input("First", ctx, assignee="dan")
    refused = await request_input("Second", ctx, assignee="erin")
    assert "First" in refused["error"]
    assert "dan" in refused["error"]
    assert [(r.title, r.status) for r in await _requests(engine)] == [
        ("First", InputRequestStatus.pending)
    ]
    assert await _notified(engine) == ["dan"]


async def test_the_next_person_can_be_asked_once_the_first_has_answered(
    runner_env: Env,
) -> None:
    client, _engine, _runner, _registry = runner_env
    execution = await _asked(runner_env)
    assert_ok(
        await client.post(_url(execution, "input"), json=_submit(), headers=DAN),
        status=202,
    )
    ctx = _ctx(execution["sessionId"], execution["initiatorId"])
    assert "error" not in await request_input("Next", ctx, assignee="erin")


async def test_a_run_that_cannot_resume_cancels_the_request_it_was_cut_off_with(
    runner_env: Env,
) -> None:
    """Left open, it would refuse every later request of the session."""
    client, engine, runner, registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    ctx = _ctx(execution["sessionId"], execution["initiatorId"])
    # The process died after the tool call, before the turn settled.
    await request_input("First", ctx, assignee="dan")
    registry.get.side_effect = RuntimeError("no agent")
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)

    assert (await _session(engine, execution["sessionId"])).status is (
        ExecutionSessionStatus.error
    )
    (request,) = await _requests(engine)
    assert request.status is InputRequestStatus.cancelled


@pytest.fixture()
def separate_connections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Back ``runner_env`` with a WAL file database, one connection per session.

    The in-memory engine shares one connection, so it cannot run two
    transactions at once. PostgreSQL, when the suite runs on it, needs nothing.
    """
    if pg_url() is not None:
        return

    async def _file_engine() -> AsyncEngine:
        return await make_sqlite_file_engine(tmp_path / "test.db")

    monkeypatch.setattr("tests.conftest.make_test_engine", _file_engine)


async def test_asking_twice_at_once_leaves_one_request_open(
    separate_connections: None, runner_env: Env
) -> None:
    """ADK runs the calls of one response concurrently, each on its own session."""
    client, engine, _runner, _registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    ctx = _ctx(execution["sessionId"], execution["initiatorId"])

    # Several rounds: without the lock, one burst does not always collide.
    for round_ in range(1, 4):
        results = await asyncio.gather(
            *(request_input(f"Ask {n}", ctx, assignee="dan") for n in range(5))
        )
        refused = [r["error"] for r in results if "error" in r]
        assert len(refused) == 4, results
        assert all("already open" in error for error in refused), refused
        assert len(await _requests(engine)) == round_
        assert len(await _notified(engine)) == round_
        async with AsyncSession(engine) as db:
            await SqlInputRequestRepository(
                db, tenant_id=DEFAULT_TEST_TENANT_ID
            ).cancel_pending(execution["sessionId"], user_id="owner")


# ---------- who may be asked, and who may ask ----------


@pytest.fixture()
async def ask_env(runner_env: Env) -> tuple[AsyncEngine, dict[str, Any], Any]:
    """The engine, a run, and the tool context of its main session."""
    client, engine, _runner, _registry = runner_env
    await _seed_people(engine)
    execution = await _execute(client)
    return (
        engine,
        execution,
        _ctx(execution["sessionId"], execution["initiatorId"]),
    )


async def test_exactly_one_destination_is_required(ask_env: Any) -> None:
    _engine, _execution, ctx = ask_env
    assert "error" in await request_input("X", ctx)
    assert "error" in await request_input(
        "X", ctx, assignee="dan", assignee_group_id="finance"
    )
    assert "error" in await request_input("X", ctx, assignee="nobody")
    assert "error" in await request_input("X", ctx, assignee_group_id="nope")


@pytest.mark.parametrize("field", ["enabled", "service_account"])
async def test_an_account_nobody_signs_in_to_is_refused(
    ask_env: Any, field: str
) -> None:
    engine, _execution, ctx = ask_env
    group = await _seed_group(engine, "dan")
    async with AsyncSession(engine) as db:
        dan = await db.get(User, "dan")
        assert dan is not None
        setattr(dan, field, field != "enabled")
        db.add(dan)
        await db.commit()

    assert "error" in await request_input("X", ctx, assignee="dan")
    assert "error" in await request_input("X", ctx, assignee_group_id=group)
    assert await _requests(engine) == []
    offered = await list_users(ctx, for_input=True)
    assert "dan" not in {u["id"] for u in offered["users"]}
    assert (await list_user_groups(ctx, for_input=True))["groups"] == []


async def test_a_destination_that_could_not_open_the_run_is_refused(
    ask_env: Any,
) -> None:
    """The run's access-control tag hides it from whoever does not hold the tag."""
    engine, execution, ctx = ask_env
    group = await _seed_group(engine, "dan")
    async with AsyncSession(engine) as db:
        db.add(
            Tag(
                id="secret",
                name="secret",
                color=next(iter(TagColor)),
                access_control=True,
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by="owner",
                updated_by="owner",
            )
        )
        await db.commit()
        db.add(WorkflowExecutionTag(resource_id=execution["id"], tag_id="secret"))
        await db.commit()

    assert "access-control" in (await request_input("X", ctx, assignee="dan"))["error"]
    by_group = await request_input("X", ctx, assignee_group_id=group)
    assert "access-control" in by_group["error"]


async def test_the_lists_offer_everyone_only_for_input(ask_env: Any) -> None:
    engine, _execution, ctx = ask_env
    await _seed_group(engine, "dan")
    assert "dan" not in {u["id"] for u in (await list_users(ctx))["users"]}
    assert "dan" in {u["id"] for u in (await list_users(ctx, for_input=True))["users"]}
    assert (await list_user_groups(ctx))["groups"] == []
    (group,) = (await list_user_groups(ctx, for_input=True))["groups"]
    assert (group["id"], group["eligible_count"]) == ("finance", 1)


async def test_only_the_initiator_s_turn_may_ask(ask_env: Any) -> None:
    """Asking someone opens the chat to them, which is not a guest's to do."""
    engine, execution, _ctx_ = ask_env
    ctx = _ctx(execution["sessionId"], execution["initiatorId"], acting="bob")
    assert (
        "started this run" in (await request_input("X", ctx, assignee="dan"))["error"]
    )
    assert await _requests(engine) == []


async def _mock_request_input(
    engine: AsyncEngine, execution: dict[str, Any], response: dict[str, Any]
) -> None:
    """Have a run answer ``request_input`` with ``response``."""
    async with AsyncSession(engine) as db:
        run = await db.get(WorkflowExecution, execution["id"])
        assert run is not None
        run.tool_mocks = [
            {
                "mcpServerId": None,
                "toolName": "request_input",
                "responses": [response],
            }
        ]
        db.add(run)
        await db.commit()


async def test_a_text_mock_is_the_answer(ask_env: Any) -> None:
    engine, execution, ctx = ask_env
    await _mock_request_input(engine, execution, {"kind": "text", "value": "B-42"})
    result = await request_input("X", ctx, assignee="dan")
    assert (result["status"], result["values"]) == ("answered", "B-42")


async def test_a_mocked_request_asks_nobody(ask_env: Any) -> None:
    engine, execution, ctx = ask_env
    await _mock_request_input(
        engine,
        execution,
        {"kind": "structured", "value": {"values": {"code": "B-1"}}},
    )

    # Still validated, so a draft run fails where a real one would.
    assert "error" in await request_input("X", ctx, assignee="nobody")
    result = await request_input("X", ctx, assignee="dan")
    assert result["mocked"] is True
    assert result["status"] == "answered"
    assert result["values"] == {"code": "B-1"}
    assert await _requests(engine) == []
    async with AsyncSession(engine) as db:
        assert (await db.exec(select(Notification))).all() == []
