"""Tests for the generation run of "Generate workflow".

``services.workflow_design.start_workflow_generation`` queues the prompt on the
workflow's design session; the session runner runs the turn and hands its
outcome to ``finish_workflow_generation``. Both run outside FastAPI's request
scope and open database sessions of their own on
``infrastructure.database.engine``, so each test monkeypatches that engine to a
throwaway database and drives the runner with fake singletons (agent registry,
session service, skill store) plus a monkeypatched summarizer -- the LLM never
runs.
"""

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from ag_ui.core import EventType, RunErrorEvent, RunFinishedEvent
from google.adk.sessions import InMemorySessionService
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from models.agent_skill import AgentSkill
from models.execution_session import ExecutionSession, ExecutionSessionStatus
from models.notification import Notification, NotificationType
from models.workflow import Workflow, WorkflowStatus
from models.workflow_task_template import WorkflowTaskTemplate
from repositories.execution_session import SqlExecutionSessionRepository
from services.session_inputs import SessionInput
from services.session_runner import SessionRunner
from services.workflow_design import (
    NO_TASK_TEMPLATES_REASON,
    SKILL_NOT_READY_REASON,
    UNEXPECTED_FAILURE_REASON,
    _agent_run_failed_reason,
    start_workflow_generation,
)
from tests._engine import make_test_engine
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_tenant, seed_users

_SHA = "a" * 40


@pytest_asyncio.fixture()
async def engine(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncEngine, None]:
    """Yield a throwaway engine and point the job's module-level engine at it."""
    eng = await make_test_engine()
    await seed_users(eng, ids=("owner",))
    await seed_tenant(eng)

    monkeypatch.setattr("infrastructure.database.engine", eng)
    yield eng
    await eng.dispose()


async def _seed(eng: AsyncEngine) -> tuple[str, str]:
    """Insert a skill + a generating workflow; return ``(wf_id, session_id)``.

    The workflow's ``session_id`` is its design session — the chat the
    background run posts the prompt into.
    """
    async with AsyncSession(eng, expire_on_commit=False) as db:
        skill = AgentSkill(
            name="skill-a",
            repo_url="https://example.com/repo",
            repo_path="",
            commit_sha=_SHA,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by="owner",
            updated_by="owner",
        )
        db.add(skill)
        await db.commit()
        workflow = Workflow(
            name="wf-a",
            agent_skill_id=skill.id,
            session_id="design-sess-1",
            agent_skill_commit_sha=_SHA,
            status=WorkflowStatus.generating,
            tenant_id=DEFAULT_TEST_TENANT_ID,
            created_by="owner",
            updated_by="owner",
        )
        db.add(workflow)
        await db.commit()
        return workflow.id, workflow.session_id


async def _add_template(eng: AsyncEngine, workflow_id: str) -> None:
    async with AsyncSession(eng) as db:
        db.add(
            WorkflowTaskTemplate(
                workflow_id=workflow_id,
                title="Generated step",
                tenant_id=DEFAULT_TEST_TENANT_ID,
                created_by="owner",
                updated_by="owner",
            )
        )
        await db.commit()


def _fakes(
    tmp_path: Path,
    *,
    run_registers: bool = False,
    eng: AsyncEngine | None = None,
    run_error: RunErrorEvent | None = None,
) -> tuple[MagicMock, InMemorySessionService, MagicMock]:
    """Build the (registry, session_service, skills_store) fakes for the job.

    When ``run_registers`` is set the fake agent run inserts one template into
    the workflow's task templates, standing in for the ``register_task_templates``
    call a real initial-design run makes.

    When ``run_error`` is set the fake run yields it and ends normally, which is
    how ``ADKAgent`` reports an LLM failure — it does not raise.
    """
    skill_dir = tmp_path / "skill"
    skill_dir.mkdir(exist_ok=True)

    captured: dict[str, Any] = {}

    async def _run(input_data: Any) -> AsyncGenerator[Any, None]:
        captured["input"] = input_data
        if run_registers:
            assert eng is not None
            async with AsyncSession(eng) as db:
                designed = (
                    await db.exec(
                        select(Workflow).where(
                            Workflow.session_id == input_data.thread_id
                        )
                    )
                ).first()
                assert designed is not None
                db.add(
                    WorkflowTaskTemplate(
                        workflow_id=designed.id,
                        title="Generated step",
                        tenant_id=DEFAULT_TEST_TENANT_ID,
                        created_by="owner",
                        updated_by="owner",
                    )
                )
                await db.commit()
        if run_error is not None:
            yield run_error
        else:
            yield RunFinishedEvent(
                type=EventType.RUN_FINISHED,
                thread_id=input_data.thread_id,
                run_id=input_data.run_id,
            )

    agent = MagicMock()
    agent.run = _run
    registry = MagicMock()
    registry.get.return_value = agent
    registry.captured = captured

    store = MagicMock()
    store.skill_dir = MagicMock(return_value=skill_dir)

    return registry, InMemorySessionService(), store


async def _generate(
    eng: AsyncEngine,
    workflow_id: str,
    registry: MagicMock,
    session_service: InMemorySessionService,
    store: MagicMock,
) -> None:
    """Queue the generation run as "Generate workflow" does, then run its turn."""
    async with AsyncSession(eng, expire_on_commit=False) as db:
        await start_workflow_generation(
            SqlExecutionSessionRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID),
            workflow_id,
            "Build me a report",
            session_id="design-sess-1",
            user_id="owner",
            session_service=session_service,
            app_name="A2Flow",
        )
    await SessionRunner(
        registry=registry,
        skills_store=store,
        session_service=session_service,
        app_name="A2Flow",
    ).run_turn("design-sess-1", DEFAULT_TEST_TENANT_ID)


async def _workflow_row(eng: AsyncEngine, workflow_id: str) -> Workflow:
    async with AsyncSession(eng) as db:
        workflow = await db.get(Workflow, workflow_id)
        assert workflow is not None
        return workflow


async def test_generation_job_success_sets_draft_and_notifies(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrastructure.agent import AgentKind

    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path, run_registers=True, eng=engine)

    async def _fake_summarize(transcript: str, **_: Any) -> str:
        return "A summary of the design"

    async def _fake_describe(transcript: str, **_: Any) -> str:
        return "Builds the weekly report for you."

    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _fake_summarize
    )
    monkeypatch.setattr(
        "services.workflow_design.describe_design_transcript", _fake_describe
    )

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.draft
    assert workflow.generation_error is None
    assert workflow.generated_prompt == "A summary of the design"
    assert workflow.description == "Builds the weekly report for you."

    # The run went through the initial-design agent with the prompt as the
    # user message, keyed by the session owner.
    assert registry.get.call_args.kwargs["kind"] is AgentKind.initial_design
    input_data = registry.captured["input"]
    assert input_data.thread_id == "design-sess-1"
    assert input_data.messages[0].content == "Build me a report"
    assert input_data.forwarded_props["userId"] == "owner"

    async with AsyncSession(engine) as db:
        notifications = (await db.exec(select(Notification))).all()
    assert len(notifications) == 1
    assert notifications[0].type is NotificationType.workflow_draft_ready
    assert notifications[0].user_id == "owner"
    assert notifications[0].workflow_id == wf_id


async def test_generation_job_without_templates_fails_the_workflow(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path)

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert "no task templates" in (workflow.generation_error or "")


async def test_generation_job_failure_lands_on_the_row(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Any crash must settle the workflow as failed — nothing else clears 'generating'."""
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path)
    store.skill_dir = MagicMock(return_value=tmp_path / "missing-revision")

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert workflow.generation_error == SKILL_NOT_READY_REASON


async def test_generation_job_failure_notifies_the_triggering_user(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """A failure the user cannot see happen must reach them through the bell."""
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path)

    await _generate(engine, wf_id, registry, session_service, store)

    async with AsyncSession(engine) as db:
        notifications = (await db.exec(select(Notification))).all()
    assert len(notifications) == 1
    assert notifications[0].type is NotificationType.workflow_generation_failed
    assert notifications[0].user_id == "owner"
    assert notifications[0].workflow_id == wf_id
    assert notifications[0].body == NO_TASK_TEMPLATES_REASON


async def test_generation_job_run_error_reports_the_agent_failure(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """An LLM failure arrives as an event, not an exception, and must be reported as one.

    Without inspecting the stream the job would fall through to the
    empty-templates check and blame the agent for registering nothing, hiding
    the fact that the run never got off the ground.
    """
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(
        tmp_path,
        run_error=RunErrorEvent(
            type=EventType.RUN_ERROR,
            message="429 RESOURCE_EXHAUSTED: quota exceeded",
            code="BACKGROUND_EXECUTION_ERROR",
        ),
    )

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert workflow.generation_error == _agent_run_failed_reason(
        "BACKGROUND_EXECUTION_ERROR"
    )
    # The raw provider text stays server-side.
    assert "RESOURCE_EXHAUSTED" not in (workflow.generation_error or "")


async def test_generation_job_run_error_wins_over_registered_templates(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """A run that errored mid-way is not a draft, however much it managed to register."""
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(
        tmp_path,
        run_registers=True,
        eng=engine,
        run_error=RunErrorEvent(
            type=EventType.RUN_ERROR, message="stream died", code="EXECUTION_ERROR"
        ),
    )

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert workflow.generation_error == _agent_run_failed_reason("EXECUTION_ERROR")
    # The partial design survives, so the user can continue in the design chat.
    async with AsyncSession(engine) as db:
        templates = (await db.exec(select(WorkflowTaskTemplate))).all()
    assert len(templates) == 1


async def test_generation_job_summarizer_failure_falls_back(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A summarizer hiccup must not fail a generation that produced task templates."""
    wf_id, _session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path, run_registers=True, eng=engine)

    async def _boom(transcript: str, **_: Any) -> str:
        raise RuntimeError("LLM down")

    monkeypatch.setattr("services.workflow_design.summarize_design_transcript", _boom)

    await _generate(engine, wf_id, registry, session_service, store)

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.draft


async def _generate_with_description(
    engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    describe: Any,
    *,
    typed: str | None = None,
) -> Workflow:
    """Run the generation job with ``describe`` standing in for the describer.

    ``typed`` is a description a developer saved while the design was still
    generating.
    """
    wf_id, _session_id = await _seed(engine)
    if typed is not None:
        async with AsyncSession(engine) as db:
            row = await db.get(Workflow, wf_id)
            assert row is not None
            row.description = typed
            db.add(row)
            await db.commit()
    registry, session_service, store = _fakes(tmp_path, run_registers=True, eng=engine)

    async def _fake_summarize(transcript: str, **_: Any) -> str:
        return "A summary of the design"

    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _fake_summarize
    )
    monkeypatch.setattr("services.workflow_design.describe_design_transcript", describe)
    await _generate(engine, wf_id, registry, session_service, store)
    return await _workflow_row(engine, wf_id)


async def test_generation_job_keeps_a_description_typed_meanwhile(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _describe(transcript: str, **_: Any) -> str:
        return "AI blurb"

    workflow = await _generate_with_description(
        engine, tmp_path, monkeypatch, _describe, typed="Typed by a developer"
    )
    assert workflow.description == "Typed by a developer"


async def test_generation_job_describer_failure_leaves_description_empty(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never falls back to the transcript: that is what requesters must not see."""

    async def _boom(transcript: str, **_: Any) -> str:
        raise RuntimeError("LLM down")

    workflow = await _generate_with_description(engine, tmp_path, monkeypatch, _boom)
    assert workflow.status is WorkflowStatus.draft
    assert workflow.description is None
    assert workflow.generated_prompt == "A summary of the design"


async def test_generation_that_cannot_be_queued_fails_the_workflow(
    engine: AsyncEngine,
) -> None:
    """Nothing else would ever finish a workflow whose run never got queued."""
    wf_id, session_id = await _seed(engine)
    async with AsyncSession(engine, expire_on_commit=False) as db:
        sessions = SqlExecutionSessionRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID)
        await sessions.ensure_design(
            workflow_id=wf_id, session_id=session_id, user_id="owner"
        )
        # The session is already busy, so the generation input is refused.
        await sessions.queue_input(
            session_id,
            SessionInput(kind="message", text="hi").model_dump(),
            user_id="owner",
        )
        await start_workflow_generation(
            sessions,
            wf_id,
            "Build me a report",
            session_id=session_id,
            user_id="owner",
            session_service=InMemorySessionService(),
            app_name="A2Flow",
        )

    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert workflow.generation_error == UNEXPECTED_FAILURE_REASON


async def test_generation_is_finished_before_its_session_leaves_running(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process dying mid-summary must leave the session due, not the workflow generating."""
    wf_id, session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path, run_registers=True, eng=engine)
    seen: list[ExecutionSessionStatus] = []

    async def _fake_summarize(transcript: str, **_: Any) -> str:
        async with AsyncSession(engine) as db:
            row = await db.get(ExecutionSession, session_id)
            assert row is not None
            seen.append(row.status)
        return "A summary"

    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _fake_summarize
    )

    await _generate(engine, wf_id, registry, session_service, store)

    assert seen == [ExecutionSessionStatus.running]
    assert (await _workflow_row(engine, wf_id)).status is WorkflowStatus.draft


async def test_a_generation_cut_off_after_its_turn_fails_the_workflow(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """Its turn ended but its outcome was lost with the process: fail it, run nothing."""
    wf_id, session_id = await _seed(engine)
    registry, session_service, store = _fakes(tmp_path)
    async with AsyncSession(engine, expire_on_commit=False) as db:
        sessions = SqlExecutionSessionRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID)
        await sessions.ensure_design(
            workflow_id=wf_id, session_id=session_id, user_id="owner"
        )
        await sessions.set_state(
            session_id, status=ExecutionSessionStatus.running, user_id="owner"
        )

    await SessionRunner(
        registry=registry,
        skills_store=store,
        session_service=session_service,
        app_name="A2Flow",
    ).run_turn(session_id, DEFAULT_TEST_TENANT_ID)

    registry.get.assert_not_called()
    workflow = await _workflow_row(engine, wf_id)
    assert workflow.status is WorkflowStatus.failed
    assert workflow.generation_error == UNEXPECTED_FAILURE_REASON
    async with AsyncSession(engine) as db:
        row = await db.get(ExecutionSession, session_id)
    assert row is not None
    assert row.status is ExecutionSessionStatus.idle
