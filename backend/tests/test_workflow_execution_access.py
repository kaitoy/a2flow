"""Access-control tests for workflow-execution-scoped operations.

Every operation on a workflow execution (get, list, messages, task listing,
agent stream, task status update) is restricted by who the caller is to the run.
The execution initiator and super admins may do all of them; the designated
approvers of its approvals and plain admins get the read-only ones (get, list,
messages, task listing, reading a single task) but not the ones that act (agent
stream, task status update); deletion is an admin's -- see
``services/workflow_execution_access.py``. A run's task
list is fixed at execute time, so there is no create or delete endpoint for
tasks; the auth test stub reads roles from the ``X-User-Roles`` header
(defaulting to ``super_admin``), so these tests pass explicit role headers to
model each participant.
"""

from collections.abc import AsyncGenerator
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from google.adk.sessions import InMemorySessionService
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel.ext.asyncio.session import AsyncSession

from models.agent_skill import AgentSkill, SkillSyncStatus
from models.approval import Approval, ApprovalStatus
from models.execution_session import (
    ExecutionSession,
    ExecutionSessionStatus,
    SessionStreamEvent,
)
from models.user_group import UserGroup, UserGroupMember
from models.workflow_execution import WorkflowExecution
from models.workflow_task import WorkflowTask
from tests._engine import make_test_engine
from tests._envelope import assert_err, assert_ok
from tests._seed import (
    DEFAULT_TEST_TENANT_ID,
    seed_branch_session,
    seed_tenant,
    seed_users,
)
from tests.conftest import FAKE_COMMIT_SHA, _install_auth_overrides

#: Headers modeling the execution initiator without any role.
OWNER = {"X-User-Id": "owner", "X-User-Roles": ""}
#: Headers modeling a designated approver (see :func:`_insert_approval`).
APPROVER = {"X-User-Id": "carol", "X-User-Roles": "approver"}
#: Headers modeling an unrelated authenticated user holding non-admin roles.
UNRELATED = {"X-User-Id": "bob", "X-User-Roles": "developer,requester,approver"}
#: Headers modeling an unrelated super admin.
SUPER_ADMIN = {"X-User-Id": "alice", "X-User-Roles": "super_admin"}
#: Headers modeling an unrelated plain admin (read-only bypass, no action bypass).
ADMIN = {"X-User-Id": "dave", "X-User-Roles": "admin"}


#: Id and published revision of the AgentSkill every seeded session references.
SKILL_ID = "skill-1"


async def _seed_skill(eng: AsyncEngine) -> None:
    """Insert the AgentSkill the seeded sessions run on, with a published revision.

    ``skill_agent`` reads the skill to locate its revision directory, so the
    agent-stream tests need a real row rather than a dangling id.
    """
    async with AsyncSession(eng) as db:
        db.add(
            AgentSkill(
                id=SKILL_ID,
                name="skill",
                repo_url="https://example.com/repo",
                repo_path="",
                sync_status=SkillSyncStatus.ready,
                commit_sha=FAKE_COMMIT_SHA,
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by="owner",
                updated_by="owner",
            )
        )
        await db.commit()


@pytest_asyncio.fixture()
async def access_env(
    mock_agent_registry: MagicMock,
    mock_skill_manager: MagicMock,
    real_session_service: InMemorySessionService,
) -> AsyncGenerator[tuple[AsyncClient, AsyncEngine], None]:
    """Yield an API client and its engine, with users seeded and agents mocked."""
    from dependencies.singletons import (
        get_agent_registry,
        get_session_service,
        get_skill_manager,
    )
    from infrastructure.database import get_session
    from main import app

    mem_engine = await make_test_engine()
    await seed_users(mem_engine)
    await seed_tenant(mem_engine)
    await _seed_skill(mem_engine)

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSession(mem_engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_agent_registry] = lambda: mock_agent_registry
    app.dependency_overrides[get_session_service] = lambda: real_session_service
    app.dependency_overrides[get_skill_manager] = lambda: mock_skill_manager
    _install_auth_overrides(app)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield ac, mem_engine
    finally:
        app.dependency_overrides.clear()
        await mem_engine.dispose()


async def _seed_session(eng: AsyncEngine, *, user_id: str = "owner") -> str:
    """Insert a WorkflowExecution owned by ``user_id`` and return its primary key."""
    async with AsyncSession(eng) as db:
        execution = WorkflowExecution(
            session_id="sess-1",
            name="wf",
            agent_skill_id=SKILL_ID,
            agent_skill_name="skill",
            agent_skill_repo_url="https://example.com/repo",
            agent_skill_repo_path="",
            agent_skill_commit_sha=FAKE_COMMIT_SHA,
            initiator_id=user_id,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by=user_id,
            updated_by=user_id,
        )
        db.add(execution)
        await db.commit()
        await db.refresh(execution)
        execution_id = execution.id
        # Tests that seed a second run reuse the session id; the first run's
        # main-session row is the one the session endpoints resolve.
        seeded = await db.get(ExecutionSession, "sess-1") is not None
    if not seeded:
        await seed_branch_session(eng, execution_id, "sess-1", user_id=user_id)
    return execution_id


async def _insert_approval(
    eng: AsyncEngine,
    *,
    workflow_execution_id: str,
    approver: str = "carol",
    status: ApprovalStatus = ApprovalStatus.pending,
) -> str:
    """Insert an Approval addressed to ``approver`` and return its id."""
    async with AsyncSession(eng) as db:
        approval = Approval(
            workflow_execution_id=workflow_execution_id,
            title="Approve me",
            status=status,
            approver=approver,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by="owner",
            updated_by="owner",
        )
        db.add(approval)
        await db.commit()
        await db.refresh(approval)
        return approval.id


async def _seed_task(eng: AsyncEngine, execution_id: str) -> str:
    """Insert a WorkflowTask directly and return its id.

    There is no create endpoint -- a run's tasks are copied from templates at
    execute time -- so the access tests seed one straight into the database,
    the same way :func:`_insert_approval` seeds an Approval.
    """
    async with AsyncSession(eng) as db:
        task = WorkflowTask(
            workflow_execution_id=execution_id,
            title="Step 1",
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by="owner",
            updated_by="owner",
        )
        task_id = task.id
        db.add(task)
        await db.commit()
    return task_id


# ---------- session read access ----------


async def test_owner_without_roles_can_get_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(f"/api/v1/workflow-executions/{execution_id}", headers=OWNER)
    )


async def test_unrelated_user_cannot_get_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}", headers=UNRELATED
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_designated_approver_can_get_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id, approver="carol")
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}", headers=APPROVER
        )
    )


async def test_approver_of_other_session_cannot_get_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    other_execution = await _seed_session(eng)
    # carol approves in *another* session only.
    await _insert_approval(eng, workflow_execution_id=other_execution, approver="carol")
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}", headers=APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_super_admin_can_get_any_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}", headers=SUPER_ADMIN
        )
    )


async def test_admin_can_get_any_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(f"/api/v1/workflow-executions/{execution_id}", headers=ADMIN)
    )


async def test_missing_session_is_404_even_for_unrelated_user(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, _ = access_env
    res = await client.get("/api/v1/workflow-executions/nonexistent", headers=UNRELATED)
    assert_err(res, "NOT_FOUND", 404)


async def test_owner_sees_own_execution_in_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get("/api/v1/workflow-executions", headers=OWNER)
    ids = {item["id"] for item in assert_ok(res)}
    assert execution_id in ids


async def test_unrelated_user_does_not_see_others_execution_in_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get("/api/v1/workflow-executions", headers=UNRELATED)
    ids = {item["id"] for item in assert_ok(res)}
    assert execution_id not in ids


@pytest.mark.parametrize(
    "status",
    [
        ApprovalStatus.pending,
        ApprovalStatus.approved,
        ApprovalStatus.rejected,
        ApprovalStatus.returned,
    ],
)
async def test_designated_approver_sees_assigned_execution_in_list(
    access_env: tuple[AsyncClient, AsyncEngine], status: ApprovalStatus
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id, status=status)
    res = await client.get("/api/v1/workflow-executions", headers=APPROVER)
    ids = {item["id"] for item in assert_ok(res)}
    assert execution_id in ids


async def test_approver_of_other_session_does_not_see_it_in_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    other_execution = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=other_execution, approver="carol")
    res = await client.get("/api/v1/workflow-executions", headers=APPROVER)
    ids = {item["id"] for item in assert_ok(res)}
    assert execution_id not in ids


async def test_super_admin_sees_all_executions_in_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    id_a = await _seed_session(eng, user_id="owner")
    id_b = await _seed_session(eng, user_id="bob")
    res = await client.get("/api/v1/workflow-executions", headers=SUPER_ADMIN)
    ids = {item["id"] for item in assert_ok(res)}
    assert {id_a, id_b} <= ids


async def test_admin_sees_all_executions_in_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    id_a = await _seed_session(eng, user_id="owner")
    id_b = await _seed_session(eng, user_id="bob")
    res = await client.get("/api/v1/workflow-executions", headers=ADMIN)
    ids = {item["id"] for item in assert_ok(res)}
    assert {id_a, id_b} <= ids


async def test_execution_list_scoping_composes_with_filters(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    own_id = await _seed_session(eng)
    unrelated_id = await _seed_session(eng, user_id="bob")
    res = await client.get(
        "/api/v1/workflow-executions",
        params={"limit": 10, "offset": 0, "s": "-createdAt"},
        headers=OWNER,
    )
    ids = {item["id"] for item in assert_ok(res)}
    assert own_id in ids
    assert unrelated_id not in ids


# ---------- messages / tasks / input / stream ----------


async def test_unrelated_user_cannot_get_messages(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/messages",
        headers=UNRELATED,
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_approver_can_get_messages(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/messages",
            headers=APPROVER,
        )
    )


async def test_admin_can_get_messages(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/messages",
            headers=ADMIN,
        )
    )


async def test_unrelated_user_cannot_list_session_tasks(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/workflow-tasks", headers=UNRELATED
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_admin_can_list_session_tasks(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/workflow-tasks", headers=ADMIN
        )
    )


async def test_unrelated_user_cannot_list_tool_invocations(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/tool-invocations",
        headers=UNRELATED,
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_admin_can_list_tool_invocations(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/tool-invocations",
            headers=ADMIN,
        )
    )


async def test_owner_can_list_tool_invocations(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/tool-invocations",
            headers=OWNER,
        )
    )


async def test_listing_tool_invocations_of_an_unknown_run_returns_404(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, _ = access_env
    res = await client.get(
        "/api/v1/workflow-executions/nope/tool-invocations", headers=ADMIN
    )
    assert_err(res, "NOT_FOUND", 404)


def _input_url(execution_id: str, session_id: str = "sess-1") -> str:
    """URL of a session's input endpoint, by default the main session :func:`_seed_session` seeds."""
    return f"/api/v1/workflow-executions/{execution_id}/sessions/{session_id}/input"


async def _wait_on_a_form(eng: AsyncEngine) -> None:
    """Leave the seeded main session paused on a ``render_a2ui`` call ``tc-1``."""
    async with AsyncSession(eng) as db:
        row = await db.get(ExecutionSession, "sess-1")
        assert row is not None
        row.status = ExecutionSessionStatus.waiting_for_input
        row.waiting_on = [{"tool_call_id": "tc-1", "name": "render_a2ui"}]
        db.add(row)
        await db.commit()


async def test_unrelated_user_cannot_send_input(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.post(
        _input_url(execution_id), json={"message": "hi"}, headers=UNRELATED
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_admin_cannot_send_input(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """A plain admin can view an execution but must not be able to drive its agent."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.post(
        _input_url(execution_id), json={"message": "hi"}, headers=ADMIN
    )
    assert_err(res, "FORBIDDEN", 403)


@pytest.mark.parametrize("status", list(ApprovalStatus))
async def test_approver_cannot_send_a_message(
    access_env: tuple[AsyncClient, AsyncEngine], status: ApprovalStatus
) -> None:
    """Deciding is an approver's whole part: neither before nor after may they drive the run."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id, status=status)
    res = await client.post(
        _input_url(execution_id), json={"message": "hi"}, headers=APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_approver_cannot_send_a_message_to_a_branch(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    await seed_branch_session(eng, execution_id, "branch-1", parent_id="sess-1")
    res = await client.post(
        _input_url(execution_id, "branch-1"), json={"message": "hi"}, headers=APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_approver_cannot_attach_a_file(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    res = await client.post(
        f"/api/v1/workflow-executions/{execution_id}/files",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        headers=APPROVER,
    )
    assert_err(res, "FORBIDDEN", 403)


@pytest.mark.parametrize("headers", [OWNER, SUPER_ADMIN], ids=["owner", "super_admin"])
async def test_initiator_and_super_admin_can_send_a_message(
    access_env: tuple[AsyncClient, AsyncEngine], headers: dict[str, str]
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.post(
        _input_url(execution_id), json={"message": "hi"}, headers=headers
    )
    assert assert_ok(res, status=202)["status"] == "queued"


_FORM_ANSWER = {"a2uiAction": {"toolCallId": "tc-1", "content": "submitted"}}


async def test_approver_cannot_answer_a_form(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """A designated approver may not submit a form the agent rendered."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    await _wait_on_a_form(eng)
    res = await client.post(
        _input_url(execution_id), json=_FORM_ANSWER, headers=APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_super_admin_cannot_answer_a_form(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _wait_on_a_form(eng)
    res = await client.post(
        _input_url(execution_id), json=_FORM_ANSWER, headers=SUPER_ADMIN
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_owner_can_answer_a_form(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _wait_on_a_form(eng)
    res = await client.post(_input_url(execution_id), json=_FORM_ANSWER, headers=OWNER)
    assert assert_ok(res, status=202)["status"] == "queued"


async def _finish_a_turn(eng: AsyncEngine) -> None:
    """Record a finished turn on the seeded main session's stream."""
    async with AsyncSession(eng) as db:
        db.add(
            SessionStreamEvent(
                session_id="sess-1",
                run_id="r",
                payload={"type": "RUN_FINISHED", "threadId": "sess-1", "runId": "r"},
            )
        )
        await db.commit()


async def test_admin_can_watch_the_stream(
    access_env: tuple[AsyncClient, AsyncEngine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Watching is a read: a plain admin may follow a run they cannot drive."""
    client, eng = access_env
    # The stream outlives the request's database session, so it reads through
    # the application engine.
    monkeypatch.setattr("infrastructure.database.engine", eng)
    execution_id = await _seed_session(eng)
    await _finish_a_turn(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/stream",
        headers=ADMIN,
    )
    assert res.status_code == 200
    assert "RUN_FINISHED" in res.text


async def test_stream_releases_the_request_connection_before_streaming(
    access_env: tuple[AsyncClient, AsyncEngine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An open stream must not pin the request session's pooled connection.

    The authorization reads leave that session in a transaction, and FastAPI
    closes it only after the response, so without an explicit close every idle
    viewer would hold a connection for as long as it watched.
    """
    from infrastructure.database import get_session
    from main import app

    client, eng = access_env
    execution_id = await _seed_session(eng)
    inner = app.dependency_overrides[get_session]
    opened: list[AsyncSession] = []

    async def _capture() -> AsyncGenerator[AsyncSession, None]:
        async for db in inner():
            opened.append(db)
            yield db

    async def _stream(*_: object, **__: object) -> AsyncGenerator[str, None]:
        assert not opened[0].in_transaction()
        yield "data: {}\n\n"

    app.dependency_overrides[get_session] = _capture
    monkeypatch.setattr("routers.workflow_executions.stream_events", _stream)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/stream",
        headers=ADMIN,
    )
    assert res.status_code == 200
    assert opened


async def test_unrelated_user_cannot_watch_the_stream(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.get(
        f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/stream",
        headers=UNRELATED,
    )
    assert_err(res, "FORBIDDEN", 403)


# ---------- task status update ----------


async def test_approver_cannot_advance_a_task(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """A designated approver reads the run's tasks but may not advance any."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    task_id = await _seed_task(eng, execution_id)
    res = await client.patch(
        f"/api/v1/workflow-tasks/{task_id}",
        json={"status": "in_progress"},
        headers=APPROVER,
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_unrelated_user_cannot_read_task(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    task_id = await _seed_task(eng, execution_id)
    res = await client.get(f"/api/v1/workflow-tasks/{task_id}", headers=UNRELATED)
    assert_err(res, "FORBIDDEN", 403)


async def test_admin_can_read_but_not_update_task(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """A plain admin can read a single task but must not change its status."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    task_id = await _seed_task(eng, execution_id)
    assert_ok(await client.get(f"/api/v1/workflow-tasks/{task_id}", headers=ADMIN))
    res = await client.patch(
        f"/api/v1/workflow-tasks/{task_id}",
        json={"status": "in_progress"},
        headers=ADMIN,
    )
    assert_err(res, "FORBIDDEN", 403)


# ---------- deletion is admin-or-super-admin only ----------
#
# Gated by the router's `require_roles(Role.admin)` dependency rather than by
# `WorkflowExecutionAccessPolicy`, so it is a flat role check with no
# ownership component: the initiator gets no special treatment.


async def test_approver_cannot_delete_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_approval(eng, workflow_execution_id=execution_id)
    res = await client.delete(
        f"/api/v1/workflow-executions/{execution_id}", headers=APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_owner_cannot_delete_session_without_admin_role(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """Being the execution's own initiator is no longer sufficient to delete it."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    res = await client.delete(
        f"/api/v1/workflow-executions/{execution_id}", headers=OWNER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_super_admin_can_delete_session(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.delete(
            f"/api/v1/workflow-executions/{execution_id}", headers=SUPER_ADMIN
        )
    )


async def test_admin_can_delete_session_even_when_not_initiator(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """A plain admin may delete an execution they did not initiate."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    assert_ok(
        await client.delete(
            f"/api/v1/workflow-executions/{execution_id}", headers=ADMIN
        )
    )


# ---------- access through a group-addressed approval ----------
#
# An approval addressed to a UserGroup shares the execution's chat with every
# member holding ``approver``, exactly as a user-addressed one does with its
# named user. Membership alone is not enough: the role gate in
# ``ApproverGroupResolver`` is what keeps a group's non-approver members out.

#: Headers modeling a member of the approver group who holds the role.
GROUP_APPROVER = {"X-User-Id": "carol", "X-User-Roles": "approver"}
#: Headers modeling a member of the same group who holds no role at all.
GROUP_MEMBER_NO_ROLE = {"X-User-Id": "bob", "X-User-Roles": ""}


async def _insert_group_approval(
    eng: AsyncEngine,
    *,
    workflow_execution_id: str,
    group_id: str = "approver-team",
    member_ids: tuple[str, ...] = ("carol", "bob"),
) -> str:
    """Insert a group, its members, and an Approval addressed to that group.

    Args:
        eng: Engine backing the test database.
        workflow_execution_id: The run the approval belongs to.
        group_id: Primary key to give the group.
        member_ids: Users to place in the group.

    Returns:
        The approval's id.
    """
    async with AsyncSession(eng) as db:
        db.add(
            UserGroup(
                id=group_id,
                tenant_id=DEFAULT_TEST_TENANT_ID,
                name="Approver Team",
                roles=[],
                created_by="owner",
                updated_by="owner",
            )
        )
        for member_id in member_ids:
            db.add(UserGroupMember(group_id=group_id, user_id=member_id))
        # Commit the group before the approval that references it: SQLite
        # checks foreign keys immediately, and one flush does not guarantee
        # the parent row is written first.
        await db.commit()
        approval = Approval(
            workflow_execution_id=workflow_execution_id,
            title="Approve me",
            status=ApprovalStatus.pending,
            approver_group_id=group_id,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by="owner",
            updated_by="owner",
        )
        db.add(approval)
        await db.commit()
        await db.refresh(approval)
        return approval.id


async def test_group_approver_can_read_the_execution(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_group_approval(eng, workflow_execution_id=execution_id)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}", headers=GROUP_APPROVER
        )
    )


async def test_group_approver_can_get_messages(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_group_approval(eng, workflow_execution_id=execution_id)
    assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}/sessions/sess-1/messages",
            headers=GROUP_APPROVER,
        )
    )


async def test_group_approver_cannot_send_a_message(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_group_approval(eng, workflow_execution_id=execution_id)
    res = await client.post(
        _input_url(execution_id), json={"message": "hi"}, headers=GROUP_APPROVER
    )
    assert_err(res, "FORBIDDEN", 403)


async def test_group_member_without_the_role_is_denied(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    """Membership alone must not open the shared chat."""
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_group_approval(eng, workflow_execution_id=execution_id)
    assert_err(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}",
            headers=GROUP_MEMBER_NO_ROLE,
        ),
        "FORBIDDEN",
        403,
    )


async def test_non_member_approver_is_denied_a_group_execution(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    # carol is the only member; bob holds approver but is left out.
    await _insert_group_approval(
        eng, workflow_execution_id=execution_id, member_ids=("carol",)
    )
    assert_err(
        await client.get(
            f"/api/v1/workflow-executions/{execution_id}",
            headers={"X-User-Id": "bob", "X-User-Roles": "approver"},
        ),
        "FORBIDDEN",
        403,
    )


async def test_group_approver_sees_the_execution_in_the_list(
    access_env: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, eng = access_env
    execution_id = await _seed_session(eng)
    await _insert_group_approval(eng, workflow_execution_id=execution_id)
    listed = assert_ok(
        await client.get("/api/v1/workflow-executions", headers=GROUP_APPROVER)
    )
    assert execution_id in {row["id"] for row in listed}

    hidden = assert_ok(
        await client.get("/api/v1/workflow-executions", headers=GROUP_MEMBER_NO_ROLE)
    )
    assert hidden == []
