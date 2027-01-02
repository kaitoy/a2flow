"""Integration tests for the WorkflowTaskTemplate endpoints.

Templates are the workflow's pre-designed task list, edited manually through
these endpoints (and by the design agent through its tools). Listing lives on
the workflow router (``GET /workflows/{id}/task-templates``); single-template
operations live under ``/workflow-task-templates``.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from models.agent_skill import AgentSkill
from models.workflow import Workflow, WorkflowStatus
from models.workflow_published_version import WorkflowPublishedVersionTemplate
from models.workflow_task_template import (
    WorkflowTaskTemplate,
    WorkflowTaskTemplateDependency,
    WorkflowTaskTemplateUpdate,
)
from repositories.agent_skill import SqlAgentSkillRepository
from repositories.exceptions import DependencyCycleError
from repositories.mcp_server import SqlMCPServerRepository
from repositories.workflow import SqlWorkflowRepository
from repositories.workflow_task_template import SqlWorkflowTaskTemplateRepository
from tests._engine import make_postgres_engine, make_sqlite_file_engine, pg_url
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_users
from tests._workflow import (
    add_template,
    create_published_workflow,
    create_skill,
    generate_workflow,
    publish_workflow,
)


async def _draft_workflow(client: AsyncClient) -> str:
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    return str(wf["id"])


# ---------- create ----------


async def test_create_template_returns_201(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    response = await workflow_client.post(
        "/api/v1/workflow-task-templates",
        json={"workflowId": wf_id, "title": "Step 1"},
    )
    body = assert_ok(response, status=201)
    assert body["title"] == "Step 1"
    assert body["workflowId"] == wf_id
    assert "status" not in body


async def test_create_template_unknown_workflow_returns_422(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post(
        "/api/v1/workflow-task-templates",
        json={"workflowId": "nonexistent", "title": "Step"},
    )
    assert_err(response, code="FOREIGN_KEY_VIOLATION", status=422)


async def test_create_template_with_dependency(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    first = await add_template(workflow_client, wf_id, title="First")
    second = await add_template(
        workflow_client, wf_id, title="Second", depends_on_ids=[first["id"]]
    )
    assert second["dependsOnIds"] == [first["id"]]


async def test_create_template_dependency_cycle_rejected(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _draft_workflow(workflow_client)
    a = await add_template(workflow_client, wf_id, title="A")
    b = await add_template(workflow_client, wf_id, title="B", depends_on_ids=[a["id"]])
    response = await workflow_client.patch(
        f"/api/v1/workflow-task-templates/{a['id']}",
        json={"dependsOnIds": [b["id"]]},
    )
    assert_err(response, code="DEPENDENCY_CYCLE", status=409)


async def test_create_template_cross_workflow_dependency_rejected(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf1 = await generate_workflow(workflow_client, skill["id"], name="wf-one")
    wf2 = await generate_workflow(workflow_client, skill["id"], name="wf-two")
    other = await add_template(workflow_client, wf1["id"], title="Elsewhere")
    response = await workflow_client.post(
        "/api/v1/workflow-task-templates",
        json={
            "workflowId": wf2["id"],
            "title": "Bad",
            "dependsOnIds": [other["id"]],
        },
    )
    assert_err(response, code="FOREIGN_KEY_VIOLATION", status=422)


# ---------- list (on the workflow router) ----------


async def test_list_templates_empty_initially(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    response = await workflow_client.get(f"/api/v1/workflows/{wf_id}/task-templates")
    assert assert_ok(response) == []


async def test_list_templates_orders_by_created_at(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _draft_workflow(workflow_client)
    await add_template(workflow_client, wf_id, title="First")
    await add_template(workflow_client, wf_id, title="Second")
    response = await workflow_client.get(f"/api/v1/workflows/{wf_id}/task-templates")
    assert [t["title"] for t in assert_ok(response)] == ["First", "Second"]


async def test_list_templates_unknown_workflow_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.get("/api/v1/workflows/nonexistent/task-templates")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_list_templates_scoped_to_workflow(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    wf1 = await generate_workflow(workflow_client, skill["id"], name="wf-one")
    wf2 = await generate_workflow(workflow_client, skill["id"], name="wf-two")
    await add_template(workflow_client, wf1["id"], title="In one")
    await add_template(workflow_client, wf2["id"], title="In two")
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf1['id']}/task-templates"
    )
    assert [t["title"] for t in assert_ok(response)] == ["In one"]


# ---------- get / patch / delete ----------


async def test_get_template_returns_200(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    created = await add_template(workflow_client, wf_id)
    response = await workflow_client.get(
        f"/api/v1/workflow-task-templates/{created['id']}"
    )
    assert assert_ok(response)["id"] == created["id"]


async def test_get_template_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.get("/api/v1/workflow-task-templates/nonexistent")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_update_template_fields(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    created = await add_template(workflow_client, wf_id, description="old")
    response = await workflow_client.patch(
        f"/api/v1/workflow-task-templates/{created['id']}",
        json={"title": "Renamed"},
    )
    body = assert_ok(response)
    assert body["title"] == "Renamed"
    assert body["description"] == "old"


async def test_update_template_replaces_dependencies(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _draft_workflow(workflow_client)
    a = await add_template(workflow_client, wf_id, title="A")
    b = await add_template(workflow_client, wf_id, title="B")
    response = await workflow_client.patch(
        f"/api/v1/workflow-task-templates/{b['id']}",
        json={"dependsOnIds": [a["id"]]},
    )
    assert assert_ok(response)["dependsOnIds"] == [a["id"]]


async def test_delete_template_returns_200(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    created = await add_template(workflow_client, wf_id)
    response = await workflow_client.delete(
        f"/api/v1/workflow-task-templates/{created['id']}"
    )
    assert assert_ok(response, status=200) is None
    listed = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf_id}/task-templates")
    )
    assert listed == []


async def test_delete_template_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.delete(
        "/api/v1/workflow-task-templates/nonexistent"
    )
    assert_err(response, code="NOT_FOUND", status=404)


async def test_templates_cascade_with_workflow(workflow_client: AsyncClient) -> None:
    wf_id = await _draft_workflow(workflow_client)
    created = await add_template(workflow_client, wf_id)
    assert_ok(await workflow_client.delete(f"/api/v1/workflows/{wf_id}"))
    response = await workflow_client.get(
        f"/api/v1/workflow-task-templates/{created['id']}"
    )
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- parent workflow status ----------


async def _published_workflow(client: AsyncClient) -> str:
    skill = await create_skill(client)
    wf = await create_published_workflow(client, skill["id"])
    return str(wf["id"])


async def _status_of(client: AsyncClient, workflow_id: str) -> str:
    body = assert_ok(await client.get(f"/api/v1/workflows/{workflow_id}"))
    return str(body["status"])


async def test_creating_a_template_marks_a_published_workflow_modified(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _published_workflow(workflow_client)
    await add_template(workflow_client, wf_id, title="Extra step")
    assert await _status_of(workflow_client, wf_id) == "modified"


async def test_updating_a_template_marks_a_published_workflow_modified(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _published_workflow(workflow_client)
    templates = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf_id}/task-templates")
    )
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{templates[0]['id']}",
            json={"title": "Edited"},
        )
    )
    assert await _status_of(workflow_client, wf_id) == "modified"


async def test_deleting_a_template_marks_a_published_workflow_modified(
    workflow_client: AsyncClient,
) -> None:
    wf_id = await _published_workflow(workflow_client)
    extra = await add_template(workflow_client, wf_id, title="Extra step")
    await publish_workflow(workflow_client, wf_id)
    assert_ok(
        await workflow_client.delete(f"/api/v1/workflow-task-templates/{extra['id']}")
    )
    assert await _status_of(workflow_client, wf_id) == "modified"


async def test_editing_a_template_leaves_a_draft_workflow_draft(
    workflow_client: AsyncClient,
) -> None:
    """Only released task templates can drift; a draft is still being authored."""
    wf_id = await _draft_workflow(workflow_client)
    created = await add_template(workflow_client, wf_id)
    assert await _status_of(workflow_client, wf_id) == "draft"
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{created['id']}", json={"title": "Edited"}
        )
    )
    assert await _status_of(workflow_client, wf_id) == "draft"


async def test_creating_a_template_recovers_a_failed_workflow(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
) -> None:
    """Rebuilding the design by hand repairs it, whichever surface does the writing."""
    client, engine = workflow_client_with_engine
    wf_id = await _draft_workflow(client)
    async with AsyncSession(engine) as db:
        workflow = await db.get(Workflow, wf_id)
        assert workflow is not None
        workflow.status = WorkflowStatus.failed
        workflow.generation_error = "The design run registered no task templates."
        db.add(workflow)
        await db.commit()

    await add_template(client, wf_id, title="Hand-written step")

    body = assert_ok(await client.get(f"/api/v1/workflows/{wf_id}"))
    assert body["status"] == "draft"
    assert body["generationError"] is None


async def test_draft_templates_are_hidden_from_callers_who_cannot_see_the_draft(
    workflow_client: AsyncClient,
) -> None:
    """A requester gets the same 404 for a draft's templates as for the draft itself."""
    wf_id = await _draft_workflow(workflow_client)
    template = await add_template(workflow_client, wf_id, title="Secret step")
    requester = {"X-User-Roles": "requester"}

    assert_err(
        await workflow_client.get(
            f"/api/v1/workflows/{wf_id}/task-templates", headers=requester
        ),
        code="NOT_FOUND",
        status=404,
    )
    assert_err(
        await workflow_client.get(
            f"/api/v1/workflow-task-templates/{template['id']}", headers=requester
        ),
        code="NOT_FOUND",
        status=404,
    )
    reviewer = {"X-User-Roles": "reviewer"}
    assert assert_ok(
        await workflow_client.get(
            f"/api/v1/workflows/{wf_id}/task-templates", headers=reviewer
        )
    )


# ---------- edits made at once ----------


class _Design:
    """A workflow with the templates ``a`` and ``b``, edited over many sessions."""

    workflow_id = "wf"

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def write(
        self, edit: Callable[[SqlWorkflowTaskTemplateRepository], Awaitable[Any]]
    ) -> None:
        """Run one edit on a database session of its own, as a request would."""
        scope: dict[str, Any] = {"tenant_id": DEFAULT_TEST_TENANT_ID}
        async with AsyncSession(self._engine) as db:
            workflows = SqlWorkflowRepository(
                db, SqlAgentSkillRepository(db, **scope), **scope
            )
            await edit(
                SqlWorkflowTaskTemplateRepository(
                    db, workflows, SqlMCPServerRepository(db, **scope), **scope
                )
            )

    async def depend(self, template_id: str, *on: str) -> None:
        """Replace what a template depends on."""
        await self.write(
            lambda repo: repo.update(
                template_id,
                WorkflowTaskTemplateUpdate(depends_on_ids=list(on)),
                user_id="alice",
            )
        )

    async def restore(
        self, templates: Sequence[WorkflowPublishedVersionTemplate]
    ) -> None:
        """Write a published design back over the live one."""
        await self.write(
            lambda repo: repo.replace_all_for_workflow(
                self.workflow_id, templates, user_id="alice"
            )
        )

    async def edges(self) -> set[tuple[str, str]]:
        """Return the stored edges as ``(template, dependency)``."""
        async with AsyncSession(self._engine) as db:
            rows = (await db.exec(select(WorkflowTaskTemplateDependency))).all()
            return {(row.template_id, row.depends_on_id) for row in rows}


@pytest.fixture(params=["sqlite", "postgresql"])
async def design(
    request: pytest.FixtureRequest, tmp_path: Path
) -> AsyncIterator[_Design]:
    """Yield a two-template design on a database with a connection per session."""
    if request.param == "postgresql":
        if pg_url() is None:
            pytest.skip("no PostgreSQL test database is configured")
        engine = await make_postgres_engine()
    else:
        engine = await make_sqlite_file_engine(tmp_path / "race.db")
    try:
        await seed_users(engine, ("alice",))
        audit: dict[str, Any] = {
            "tenant_id": DEFAULT_TEST_TENANT_ID,
            "created_by": "alice",
            "updated_by": "alice",
        }
        async with AsyncSession(engine) as db:
            db.add(AgentSkill(id="skill", name="s", repo_url="u", **audit))
            await db.flush()
            db.add(
                Workflow(
                    id=_Design.workflow_id,
                    name="w",
                    agent_skill_id="skill",
                    session_id="design",
                    agent_skill_commit_sha="a" * 40,
                    status=WorkflowStatus.draft,
                    **audit,
                )
            )
            await db.flush()
            for template_id in ("a", "b"):
                db.add(
                    WorkflowTaskTemplate(
                        id=template_id,
                        workflow_id=_Design.workflow_id,
                        title=template_id,
                        **audit,
                    )
                )
            await db.commit()
        yield _Design(engine)
    finally:
        await engine.dispose()


async def _run_between_check_and_write(
    monkeypatch: pytest.MonkeyPatch,
    edit: Coroutine[Any, Any, None],
    rival: Coroutine[Any, Any, None],
) -> list[BaseException | None]:
    """Run ``rival`` once ``edit`` has checked its edges but not yet written them.

    Returns:
        What each of the two raised, ``None`` for the one that succeeded.
    """
    checked, resume = asyncio.Event(), asyncio.Event()
    read_edges = SqlWorkflowTaskTemplateRepository._workflow_adjacency

    async def read_then_hold(
        self: SqlWorkflowTaskTemplateRepository, workflow_id: str
    ) -> dict[str, set[str]]:
        edges = await read_edges(self, workflow_id)
        if not checked.is_set():
            checked.set()
            await resume.wait()
        return edges

    monkeypatch.setattr(
        SqlWorkflowTaskTemplateRepository, "_workflow_adjacency", read_then_hold
    )
    async with asyncio.timeout(20):
        first = asyncio.create_task(edit)
        await checked.wait()
        second = asyncio.create_task(rival)
        # Times out when the rival is made to wait, as it should be.
        await asyncio.wait({second}, timeout=0.5)
        resume.set()
        return list(await asyncio.gather(first, second, return_exceptions=True))


async def test_edits_made_at_once_cannot_close_a_cycle(
    design: _Design, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each edge is fine alone, so the later writer has to see the earlier one's."""
    first, second = await _run_between_check_and_write(
        monkeypatch, design.depend("a", "b"), design.depend("b", "a")
    )

    assert first is None
    assert isinstance(second, DependencyCycleError)
    assert await design.edges() == {("a", "b")}


async def test_a_restore_during_an_edit_cannot_close_a_cycle(
    design: _Design, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restored edges are not checked, so they must not slip in under an edit's check."""
    published = [
        WorkflowPublishedVersionTemplate(id="a", title="a"),
        WorkflowPublishedVersionTemplate(id="b", title="b", depends_on_ids=["a"]),
    ]

    await _run_between_check_and_write(
        monkeypatch, design.depend("a", "b"), design.restore(published)
    )

    assert await design.edges() == {("b", "a")}
