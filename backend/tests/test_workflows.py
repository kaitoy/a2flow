from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.adk.sessions import InMemorySessionService
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel.ext.asyncio.session import AsyncSession

from models.secret import Secret as _Secret  # noqa: F401 — registers model
from models.workflow import Workflow, WorkflowStatus
from models.workflow_task_template import WorkflowTaskTemplateDependency
from tests._envelope import assert_err, assert_ok
from tests._workflow import (
    GENERATE_BODY,
    add_template,
    app_db_session,
    create_published_workflow,
    create_skill,
    deactivate_workflow,
    discard_workflow_changes,
    generate_workflow,
    publish_workflow,
    seed_design_transcript,
)
from tests.conftest import FAKE_COMMIT_SHA


async def _fake_summarize(transcript: str, **_: Any) -> str:
    """Stand in for the summarizer LLM call."""
    return "A summary of the design"


async def _boom_summarize(transcript: str, **_: Any) -> str:
    """Summarizer that always fails, for the paths that must not call it."""
    raise RuntimeError("LLM down")


# ---------- generate ----------


async def test_generate_workflow_returns_201(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json=GENERATE_BODY
    )
    assert response.status_code == 201


async def test_generate_workflow_response_is_generating(
    workflow_client: AsyncClient,
) -> None:
    """The response is the freshly registered row, before the background job ran."""
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json=GENERATE_BODY
    )
    body = assert_ok(response, status=201)
    assert body["name"] == "my-workflow"
    assert body["status"] == "generating"
    assert body["tagIds"] == []
    # The design request is not the run prompt; it is never stored.
    assert body["prompt"] is None


async def test_generate_workflow_copies_the_skills_tags(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    tag = assert_ok(
        await workflow_client.post("/api/v1/tags", json={"name": "prod"}), status=201
    )
    assert_ok(
        await workflow_client.put(
            f"/api/v1/agent-skills/{skill['id']}/tags", json={"tagIds": [tag["id"]]}
        )
    )
    wf = await generate_workflow(workflow_client, skill["id"])
    assert wf["tagIds"] == [tag["id"]]


async def test_generate_workflow_links_knowledge_bases(
    workflow_client: AsyncClient,
) -> None:
    """Picked knowledge bases are linked before the design run starts."""
    skill = await create_skill(workflow_client)
    kb = assert_ok(
        await workflow_client.post("/api/v1/knowledge-bases", json={"name": "IT"}),
        status=201,
    )
    wf = assert_ok(
        await workflow_client.post(
            f"/api/v1/agent-skills/{skill['id']}/workflows",
            json={**GENERATE_BODY, "knowledgeBaseIds": [kb["id"]]},
        ),
        status=201,
    )
    linked = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf['id']}/knowledge-bases")
    )
    assert [k["id"] for k in linked] == [kb["id"]]


async def test_generate_workflow_unknown_knowledge_base_creates_nothing(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    assert_err(
        await workflow_client.post(
            f"/api/v1/agent-skills/{skill['id']}/workflows",
            json={**GENERATE_BODY, "knowledgeBaseIds": ["nope"]},
        ),
        code="FOREIGN_KEY_VIOLATION",
        status=422,
    )
    assert assert_ok(await workflow_client.get("/api/v1/workflows")) == []


async def test_generate_workflow_schedules_generation_job(
    workflow_client: AsyncClient, mock_generation_job: AsyncMock
) -> None:
    """The prompt is handed to the background job, not stored on the workflow."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    mock_generation_job.assert_awaited_once()
    assert mock_generation_job.await_args is not None
    assert mock_generation_job.await_args.args == (wf["id"], GENERATE_BODY["prompt"])


async def test_generate_workflow_becomes_draft_after_job(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    body = assert_ok(await workflow_client.get(f"/api/v1/workflows/{wf['id']}"))
    assert body["status"] == "draft"


async def test_generate_workflow_opens_a_design_session(
    workflow_client: AsyncClient,
) -> None:
    """Generation mints the design session's id and pins the skill revision."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    assert wf["agentSkillId"] == skill["id"]
    assert wf["agentSkillCommitSha"] == FAKE_COMMIT_SHA
    assert wf["sessionId"]


async def test_generate_workflow_missing_name_returns_422(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json={"prompt": "p"}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_generate_workflow_missing_prompt_returns_422(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json={"name": "wf"}
    )
    assert_err(response, code="VALIDATION_ERROR", status=422)


async def test_generate_workflow_unknown_skill_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post(
        "/api/v1/agent-skills/nonexistent/workflows", json=GENERATE_BODY
    )
    assert_err(response, code="NOT_FOUND", status=404)


async def test_generate_workflow_with_unpublished_skill_returns_409(
    workflow_client: AsyncClient, mock_sync_job: AsyncMock
) -> None:
    """A skill whose clone has not published a revision cannot design a workflow."""
    mock_sync_job.side_effect = None  # the clone never publishes anything
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json=GENERATE_BODY
    )
    err = assert_err(response, code="SKILL_NOT_READY", status=409)
    assert err["details"] == {"skillId": skill["id"]}


async def test_generate_workflow_duplicate_name_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json=GENERATE_BODY
    )
    assert_err(response, code="CONFLICT_UNIQUE", status=409)


# ---------- list ----------


async def test_list_workflows_empty_initially(workflow_client: AsyncClient) -> None:
    response = await workflow_client.get("/api/v1/workflows")
    assert assert_ok(response) == []


async def test_list_workflows_returns_created_workflow(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get("/api/v1/workflows")
    assert len(assert_ok(response)) == 1


async def test_list_workflows_respects_limit_param(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    for i in range(3):
        await generate_workflow(workflow_client, skill["id"], name=f"wf-{i}")
    response = await workflow_client.get("/api/v1/workflows", params={"limit": 2})
    assert len(assert_ok(response)) == 2


async def test_list_workflows_respects_offset_param(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    for i in range(3):
        await generate_workflow(workflow_client, skill["id"], name=f"wf-{i}")
    response = await workflow_client.get(
        "/api/v1/workflows", params={"limit": 10, "offset": 2}
    )
    assert len(assert_ok(response)) == 1


# ---------- sort & filter ----------


async def test_list_workflows_sort_by_name_asc(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    for name in ("Charlie", "Alpha", "Bravo"):
        await generate_workflow(workflow_client, skill["id"], name=name)
    response = await workflow_client.get("/api/v1/workflows", params={"s": "name"})
    names = [w["name"] for w in assert_ok(response)]
    assert names == ["Alpha", "Bravo", "Charlie"]


async def test_list_workflows_filter_eq_by_name(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    for name in ("Alpha", "Bravo"):
        await generate_workflow(workflow_client, skill["id"], name=name)
    response = await workflow_client.get(
        "/api/v1/workflows", params={"q": "name:eq:Bravo"}
    )
    assert [w["name"] for w in assert_ok(response)] == ["Bravo"]


async def test_list_workflows_filter_createdat_gte_returns_all(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    for name in ("Alpha", "Bravo"):
        await generate_workflow(workflow_client, skill["id"], name=name)
    response = await workflow_client.get(
        "/api/v1/workflows", params={"q": "createdAt:gte:2000-01-01T00:00:00Z"}
    )
    assert len(assert_ok(response)) == 2


async def test_list_workflows_filter_createdat_gt_future_returns_none(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"], name="Alpha")
    response = await workflow_client.get(
        "/api/v1/workflows", params={"q": "createdAt:gt:2999-01-01T00:00:00Z"}
    )
    assert assert_ok(response) == []


async def test_list_workflows_invalid_filter_field_returns_400(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.get(
        "/api/v1/workflows", params={"q": "bogus:eq:x"}
    )
    assert_err(response, code="INVALID_QUERY", status=400)


# ---------- draft visibility ----------


async def test_list_workflows_excludes_draft_for_requester(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "requester"}
    )
    assert assert_ok(response) == []


async def test_list_workflows_excludes_draft_for_approver(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "approver"}
    )
    assert assert_ok(response) == []


async def test_list_workflows_includes_draft_for_developer(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "developer"}
    )
    assert len(assert_ok(response)) == 1


async def test_list_workflows_includes_draft_for_reviewer(
    workflow_client: AsyncClient,
) -> None:
    """A reviewer sees the same drafts a developer does, to review before publishing."""
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "reviewer"}
    )
    assert len(assert_ok(response)) == 1


async def test_list_workflows_includes_draft_for_super_admin(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "super_admin"}
    )
    assert len(assert_ok(response)) == 1


async def test_list_workflows_excludes_draft_alongside_published(
    workflow_client: AsyncClient,
) -> None:
    """A requester still sees the published workflows on the same page."""
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"], name="draft-wf")
    await create_published_workflow(workflow_client, skill["id"], name="published-wf")
    response = await workflow_client.get(
        "/api/v1/workflows", headers={"X-User-Roles": "requester"}
    )
    assert [w["name"] for w in assert_ok(response)] == ["published-wf"]


# ---------- get ----------


async def test_get_workflow_returns_200(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(f"/api/v1/workflows/{created['id']}")
    assert response.status_code == 200


async def test_get_workflow_returns_correct_data(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(f"/api/v1/workflows/{created['id']}")
    assert assert_ok(response)["name"] == "my-workflow"


async def test_get_workflow_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.get("/api/v1/workflows/nonexistent")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_get_workflow_draft_returns_404_for_requester(
    workflow_client: AsyncClient,
) -> None:
    """A draft's existence is not confirmed to a caller who cannot see it."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}", headers={"X-User-Roles": "requester"}
    )
    assert_err(response, code="NOT_FOUND", status=404)


async def test_get_workflow_draft_returns_404_for_approver(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}", headers={"X-User-Roles": "approver"}
    )
    assert_err(response, code="NOT_FOUND", status=404)


async def test_get_workflow_draft_returns_200_for_developer(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}", headers={"X-User-Roles": "developer"}
    )
    assert response.status_code == 200


async def test_get_workflow_draft_returns_200_for_reviewer(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}", headers={"X-User-Roles": "reviewer"}
    )
    assert response.status_code == 200


async def test_get_workflow_published_returns_200_for_requester(
    workflow_client: AsyncClient,
) -> None:
    """Only ``draft`` is hidden -- a published workflow stays visible."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.get(
        f"/api/v1/workflows/{wf['id']}", headers={"X-User-Roles": "requester"}
    )
    assert response.status_code == 200


# ---------- create removed ----------


async def test_post_workflows_is_removed(workflow_client: AsyncClient) -> None:
    """Workflows are born from generation only; the bare POST no longer exists."""
    response = await workflow_client.post(
        "/api/v1/workflows", json={"name": "wf", "agent_skill_id": "x"}
    )
    assert response.status_code == 405


# ---------- patch ----------


async def test_update_workflow_returns_200(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.patch(
        f"/api/v1/workflows/{created['id']}", json={"name": "Renamed"}
    )
    assert response.status_code == 200


async def test_update_workflow_partial_update_leaves_other_fields_unchanged(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.patch(
        f"/api/v1/workflows/{created['id']}", json={"description": "About this"}
    )
    body = assert_ok(response)
    assert body["name"] == "my-workflow"
    assert body["description"] == "About this"


async def test_update_workflow_cannot_change_agent_skill_id(
    workflow_client: AsyncClient,
) -> None:
    """The bound skill is fixed at generation time; PATCH ignores the field."""
    skill1 = await create_skill(workflow_client)
    skill2 = await create_skill(
        workflow_client, name="skill-b", repo_url="https://github.com/x/z"
    )
    created = await generate_workflow(workflow_client, skill1["id"])
    response = await workflow_client.patch(
        f"/api/v1/workflows/{created['id']}", json={"agent_skill_id": skill2["id"]}
    )
    assert assert_ok(response)["agentSkillId"] == skill1["id"]


async def test_update_workflow_cannot_change_status(
    workflow_client: AsyncClient,
) -> None:
    """``status`` is server-managed (generation/publish); PATCH ignores it."""
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.patch(
        f"/api/v1/workflows/{created['id']}", json={"status": "published"}
    )
    assert assert_ok(response)["status"] == "draft"


async def test_update_workflow_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.patch(
        "/api/v1/workflows/nonexistent", json={"name": "X"}
    )
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- delete ----------


async def test_delete_workflow_returns_200(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.delete(f"/api/v1/workflows/{created['id']}")
    assert assert_ok(response, status=200) is None


async def test_delete_workflow_removes_from_list(workflow_client: AsyncClient) -> None:
    skill = await create_skill(workflow_client)
    created = await generate_workflow(workflow_client, skill["id"])
    await workflow_client.delete(f"/api/v1/workflows/{created['id']}")
    response = await workflow_client.get("/api/v1/workflows")
    assert assert_ok(response) == []


async def test_delete_workflow_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.delete("/api/v1/workflows/nonexistent")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_delete_agent_skill_returns_409_when_used_by_workflow(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.delete(f"/api/v1/agent-skills/{skill['id']}")
    assert_err(response, code="CONFLICT_REFERENCED", status=409)


# ---------- created_by / updated_by ----------


async def test_generate_workflow_populates_created_and_updated_by_from_header(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows",
        json=GENERATE_BODY,
        headers={"X-User-Id": "alice"},
    )
    body = assert_ok(response, status=201)
    assert body["createdBy"] == "alice"
    assert body["updatedBy"] == "alice"


async def test_generate_workflow_with_unknown_user_returns_422(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    response = await workflow_client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows",
        json=GENERATE_BODY,
        headers={"X-User-Id": "ghost-user"},
    )
    assert_err(response, code="FOREIGN_KEY_VIOLATION", status=422)


async def test_update_workflow_preserves_created_by_and_overwrites_updated_by(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    created = assert_ok(
        await workflow_client.post(
            f"/api/v1/agent-skills/{skill['id']}/workflows",
            json=GENERATE_BODY,
            headers={"X-User-Id": "alice"},
        ),
        status=201,
    )
    response = await workflow_client.patch(
        f"/api/v1/workflows/{created['id']}",
        json={"name": "Renamed"},
        headers={"X-User-Id": "bob"},
    )
    body = assert_ok(response)
    assert body["createdBy"] == "alice"
    assert body["updatedBy"] == "bob"


# ---------- publish ----------


async def test_publish_workflow_without_templates_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/publish")
    err = assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_publish_workflow_while_generating_returns_409(
    workflow_client: AsyncClient, mock_generation_job: AsyncMock
) -> None:
    mock_generation_job.side_effect = None  # the generation run never finishes
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/publish")
    assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)


async def test_publish_already_published_workflow_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/publish")
    err = assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_publish_workflow_sets_status_published(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"])
    body = await publish_workflow(workflow_client, wf["id"])
    assert body["status"] == "published"


async def test_publish_workflow_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post("/api/v1/workflows/nonexistent/publish")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_republish_after_adjustment_is_allowed(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"], title="Extra step")
    body = await publish_workflow(workflow_client, wf["id"])
    assert body["status"] == "published"


async def test_publish_workflow_does_not_resummarize(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publishing freezes the design; it never runs the summarizer."""
    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _boom_summarize
    )
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await seed_design_transcript(workflow_client, real_session_service, wf["id"])
    await add_template(workflow_client, wf["id"])

    body = await publish_workflow(workflow_client, wf["id"])
    assert body["status"] == "published"
    assert body["generatedPrompt"] is None


# ---------- generate description ----------


async def test_generate_prompt_summarizes_the_design_conversation(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _fake_summarize
    )
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await seed_design_transcript(workflow_client, real_session_service, wf["id"])

    body = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/generate-prompt")
    )
    assert body["generatedPrompt"] == "A summary of the design"
    # The user's own description is left alone -- the two fields are separate.
    assert body["description"] is None
    assert body["status"] == "draft"


async def test_generate_prompt_marks_a_published_workflow_modified(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run-time fallback text changed, so the live task templates have drifted."""
    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _fake_summarize
    )
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    await seed_design_transcript(workflow_client, real_session_service, wf["id"])

    body = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/generate-prompt")
    )
    assert body["status"] == "modified"
    assert body["generatedPrompt"] == "A summary of the design"


async def test_generate_prompt_without_a_conversation_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/generate-prompt"
    )
    err = assert_err(response, code="WORKFLOW_PROMPT_NOT_GENERATABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_generate_prompt_while_generating_returns_409(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
    mock_generation_job: AsyncMock,
) -> None:
    mock_generation_job.side_effect = None  # the generation run never finishes
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await seed_design_transcript(workflow_client, real_session_service, wf["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/generate-prompt"
    )
    assert_err(response, code="WORKFLOW_PROMPT_NOT_GENERATABLE", status=409)


async def test_generate_prompt_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post(
        "/api/v1/workflows/nonexistent/generate-prompt"
    )
    assert_err(response, code="NOT_FOUND", status=404)


async def test_generate_prompt_summarizer_failure_returns_502(
    workflow_client: AsyncClient,
    real_session_service: InMemorySessionService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unlike publish, this endpoint has nothing to deliver without the summary."""
    monkeypatch.setattr(
        "services.workflow_design.summarize_design_transcript", _boom_summarize
    )
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await seed_design_transcript(workflow_client, real_session_service, wf["id"])

    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/generate-prompt"
    )
    err = assert_err(response, code="SUMMARIZATION_FAILED", status=502)
    assert err["details"] == {"workflowId": wf["id"]}
    # The raw LLM failure never reaches the client.
    assert "LLM down" not in err["message"]


# ---------- modified ----------


async def test_patching_a_published_workflow_marks_it_modified(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    body = assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"name": "Renamed"}
        )
    )
    assert body["status"] == "modified"
    assert body["name"] == "Renamed"


async def test_patching_a_draft_workflow_leaves_it_draft(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    body = assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"name": "Renamed"}
        )
    )
    assert body["status"] == "draft"


async def test_patching_a_failed_workflow_leaves_it_failed(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
) -> None:
    """Renaming a workflow repairs nothing, so it must not clear the failure.

    Only a task-template write recovers a failed design (see
    ``SqlWorkflowRepository.mark_design_edited``); the metadata edit surfaces
    deliberately go through ``mark_modified``, which leaves ``failed`` alone.
    """
    client, engine = workflow_client_with_engine
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    async with AsyncSession(engine) as db:
        workflow = await db.get(Workflow, wf["id"])
        assert workflow is not None
        workflow.status = WorkflowStatus.failed
        workflow.generation_error = "The design agent run failed."
        db.add(workflow)
        await db.commit()

    body = assert_ok(
        await client.patch(f"/api/v1/workflows/{wf['id']}", json={"name": "Renamed"})
    )
    assert body["status"] == "failed"
    assert body["generationError"] == "The design agent run failed."


async def test_empty_patch_keeps_a_published_workflow_published(
    workflow_client: AsyncClient,
) -> None:
    """A PATCH that sets no fields changes nothing, so nothing has drifted."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    body = assert_ok(
        await workflow_client.patch(f"/api/v1/workflows/{wf['id']}", json={})
    )
    assert body["status"] == "published"


async def test_modified_workflow_executes_its_published_version(
    workflow_client: AsyncClient,
) -> None:
    """Edits made after publishing do not reach a new run."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    template = await add_template(workflow_client, wf["id"], title="Published step")
    await publish_workflow(workflow_client, wf["id"])

    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{template['id']}",
            json={"title": "Edited step"},
        )
    )
    await add_template(workflow_client, wf["id"], title="Brand new step")

    execution = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    tasks = assert_ok(
        await workflow_client.get(
            f"/api/v1/workflow-executions/{execution['id']}/workflow-tasks"
        )
    )
    assert [t["title"] for t in tasks] == ["Published step"]


async def test_modified_workflow_run_snapshots_the_published_name(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}",
            json={"name": "Renamed", "prompt": "Edited prompt"},
        )
    )
    execution = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    assert execution["name"].startswith("my-workflow-")
    assert execution["prompt"] != "Edited prompt"


async def test_republishing_promotes_the_edits_into_runs(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    template = await add_template(workflow_client, wf["id"], title="Published step")
    await publish_workflow(workflow_client, wf["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{template['id']}",
            json={"title": "Edited step"},
        )
    )
    republished = await publish_workflow(workflow_client, wf["id"])
    assert republished["status"] == "published"

    execution = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    tasks = assert_ok(
        await workflow_client.get(
            f"/api/v1/workflow-executions/{execution['id']}/workflow-tasks"
        )
    )
    assert [t["title"] for t in tasks] == ["Edited step"]


async def test_requester_can_execute_a_modified_workflow(
    workflow_client: AsyncClient,
) -> None:
    """``modified`` is still released: the last published version runs."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"name": "Renamed"}
        )
    )
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/execute",
        headers={"X-User-Roles": "requester"},
    )
    assert_ok(response, status=201)


# ---------- discard changes ----------


async def test_discard_changes_restores_the_published_design(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    first = await add_template(workflow_client, wf["id"], title="First")
    second = await add_template(
        workflow_client, wf["id"], title="Second", depends_on_ids=[first["id"]]
    )
    await publish_workflow(workflow_client, wf["id"])

    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{first['id']}", json={"title": "Edited"}
        )
    )
    assert_ok(
        await workflow_client.delete(f"/api/v1/workflow-task-templates/{second['id']}")
    )

    body = await discard_workflow_changes(workflow_client, wf["id"])
    assert body["status"] == "published"

    templates = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf['id']}/task-templates")
    )
    assert [t["title"] for t in templates] == ["First", "Second"]
    # The original template ids are reused, so the restored edges resolve.
    by_title = {t["title"]: t for t in templates}
    assert by_title["First"]["id"] == first["id"]
    assert by_title["Second"]["dependsOnIds"] == [first["id"]]


async def test_discard_changes_restores_the_published_name_and_description(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"description": "Approved"}
        )
    )
    await publish_workflow(workflow_client, wf["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}",
            json={"name": "Renamed", "description": "Draft edit"},
        )
    )

    body = await discard_workflow_changes(workflow_client, wf["id"])
    assert body["name"] == "my-workflow"
    assert body["description"] == "Approved"


async def test_discard_changes_on_a_published_workflow_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/discard-changes"
    )
    err = assert_err(response, code="WORKFLOW_NOT_MODIFIED", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_discard_changes_on_a_draft_workflow_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/discard-changes"
    )
    assert_err(response, code="WORKFLOW_NOT_MODIFIED", status=409)


async def test_discard_changes_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post(
        "/api/v1/workflows/nonexistent/discard-changes"
    )
    assert_err(response, code="NOT_FOUND", status=404)


# ---------- deactivate ----------


async def test_deactivate_published_workflow_returns_to_draft(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    body = await deactivate_workflow(workflow_client, wf["id"])
    assert body["status"] == "draft"


async def test_deactivate_modified_workflow_returns_to_draft(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"name": "Renamed"}
        )
    )
    body = await deactivate_workflow(workflow_client, wf["id"])
    assert body["status"] == "draft"


async def test_deactivate_leaves_task_templates_and_description_unchanged(
    workflow_client: AsyncClient,
) -> None:
    """Unlike discard-changes, deactivating rewrites nothing but ``status``."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"], title="Only step")
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflows/{wf['id']}", json={"description": "Approved"}
        )
    )
    await publish_workflow(workflow_client, wf["id"])

    body = await deactivate_workflow(workflow_client, wf["id"])
    assert body["description"] == "Approved"

    templates = assert_ok(
        await workflow_client.get(f"/api/v1/workflows/{wf['id']}/task-templates")
    )
    assert [t["title"] for t in templates] == ["Only step"]


async def test_deactivated_workflow_can_be_republished(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    await deactivate_workflow(workflow_client, wf["id"])
    body = await publish_workflow(workflow_client, wf["id"])
    assert body["status"] == "published"


async def test_deactivate_a_draft_workflow_returns_409(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/deactivate")
    err = assert_err(response, code="WORKFLOW_NOT_DEACTIVATABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_deactivate_a_generating_workflow_returns_409(
    workflow_client: AsyncClient, mock_generation_job: AsyncMock
) -> None:
    mock_generation_job.side_effect = None  # the generation run never finishes
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/deactivate")
    assert_err(response, code="WORKFLOW_NOT_DEACTIVATABLE", status=409)


async def test_deactivate_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post("/api/v1/workflows/nonexistent/deactivate")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_requester_cannot_execute_a_deactivated_workflow(
    workflow_client: AsyncClient,
) -> None:
    """Deactivating a published workflow revokes the ``requester`` execute path."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    await deactivate_workflow(workflow_client, wf["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/execute",
        headers={"X-User-Roles": "requester"},
    )
    err = assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_developer_can_still_execute_a_deactivated_workflow(
    workflow_client: AsyncClient,
) -> None:
    """A deactivated (now ``draft``) workflow stays testable by a developer."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    await deactivate_workflow(workflow_client, wf["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/execute",
        headers={"X-User-Roles": "developer"},
    )
    assert_ok(response, status=201)


# ---------- execute ----------


async def test_execute_workflow_returns_201_with_workflow_execution(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute")
    body = assert_ok(response, status=201)
    assert "id" in body
    assert "sessionId" in body
    assert body["name"].startswith("my-workflow-")


async def test_execute_workflow_unknown_id_returns_404(
    workflow_client: AsyncClient,
) -> None:
    response = await workflow_client.post("/api/v1/workflows/nonexistent/execute")
    assert_err(response, code="NOT_FOUND", status=404)


async def test_execute_unpublished_workflow_returns_409(
    workflow_client: AsyncClient,
) -> None:
    """A plain ``requester`` cannot run a ``draft`` workflow.

    ``developer``/``super_admin`` callers can (see
    ``test_authz.py::test_execute_draft_workflow_allowed_for_developer``), so
    this test pins the caller to ``requester`` to isolate the status check.
    """
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    await add_template(workflow_client, wf["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/execute",
        headers={"X-User-Roles": "requester"},
    )
    err = assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)
    assert err["details"]["workflowId"] == wf["id"]


async def test_execute_workflow_does_not_clone(
    workflow_client: AsyncClient,
    mock_skill_manager: MagicMock,
) -> None:
    """Cloning happens at registration and on pull, never on the hot path of a run."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])

    assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )

    mock_skill_manager.clone.assert_not_awaited()


async def test_execute_workflow_pins_the_skills_published_revision(
    workflow_client: AsyncClient,
) -> None:
    """The session records the revision it started against, not a local path.

    That is what lets any replica resolve the same code later, and what keeps a
    later pull of the skill from swapping the code out from under the run.
    """
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])

    body = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )

    assert body["agentSkillCommitSha"] == FAKE_COMMIT_SHA
    assert "skillDir" not in body


async def test_execute_workflow_snapshot_contains_skill_info(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute")
    body = assert_ok(response, status=201)
    assert body["agentSkillId"] == skill["id"]
    assert body["agentSkillName"] == skill["name"]
    assert "workflowPrompt" not in body


async def test_execute_workflow_uses_user_header(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    response = await workflow_client.post(
        f"/api/v1/workflows/{wf['id']}/execute",
        headers={"X-User-Id": "alice"},
    )
    body = assert_ok(response, status=201)
    assert body["initiatorId"] == "alice"


async def test_execute_workflow_copies_templates_into_session_tasks(
    workflow_client: AsyncClient,
) -> None:
    """Templates become pending session tasks, with dependency ids remapped."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    first = await add_template(workflow_client, wf["id"], title="First")
    second = await add_template(
        workflow_client, wf["id"], title="Second", depends_on_ids=[first["id"]]
    )
    await publish_workflow(workflow_client, wf["id"])

    execution = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    tasks = assert_ok(
        await workflow_client.get(
            f"/api/v1/workflow-executions/{execution['id']}/workflow-tasks"
        )
    )

    assert [t["title"] for t in tasks] == ["First", "Second"]
    assert all(t["status"] == "pending" for t in tasks)
    by_title = {t["title"]: t for t in tasks}
    assert by_title["Second"]["dependsOnIds"] == [by_title["First"]["id"]]
    # The copies reference the run's tasks, not the workflow's templates.
    assert by_title["First"]["id"] != first["id"]
    assert by_title["Second"]["dependsOnIds"] != [second["dependsOnIds"]]


async def test_execute_refuses_a_cyclic_design(workflow_client: AsyncClient) -> None:
    """A run never starts with a dependency dropped to break a cycle.

    Launch waits for the approval Ask requests. Starting a run without that edge
    would leave Launch governed by no approval at all.
    """
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    launch = await add_template(workflow_client, wf["id"], title="Launch")
    ask = await add_template(
        workflow_client, wf["id"], title="Ask", depends_on_ids=[launch["id"]]
    )
    await publish_workflow(workflow_client, wf["id"])
    # The API refuses an edge that closes a cycle, but checks before it writes:
    # two edits made at once can each pass. Write what they would leave behind.
    async with app_db_session() as db:
        db.add(
            WorkflowTaskTemplateDependency(
                template_id=launch["id"], depends_on_id=ask["id"]
            )
        )
        await db.commit()

    await _assert_execute_refused_without_a_run(workflow_client, wf["id"])


async def test_execute_refuses_a_design_missing_a_dependency(
    workflow_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dependency beyond the templates read in one go is not silently dropped."""
    skill = await create_skill(workflow_client)
    wf = await generate_workflow(workflow_client, skill["id"])
    launch = await add_template(workflow_client, wf["id"], title="Launch")
    ask = await add_template(workflow_client, wf["id"], title="Ask")
    assert_ok(
        await workflow_client.patch(
            f"/api/v1/workflow-task-templates/{launch['id']}",
            json={"depends_on_ids": [ask["id"]]},
        )
    )
    await publish_workflow(workflow_client, wf["id"])
    # Templates are read oldest first, so this cuts Ask off.
    monkeypatch.setattr("services.workflow.MAX_TASK_TEMPLATES", 1)

    await _assert_execute_refused_without_a_run(workflow_client, wf["id"])


async def _assert_execute_refused_without_a_run(
    client: AsyncClient, workflow_id: str
) -> None:
    """Assert executing a workflow is a 409 that leaves no execution behind."""
    response = await client.post(f"/api/v1/workflows/{workflow_id}/execute")
    err = assert_err(response, code="WORKFLOW_NOT_RUNNABLE", status=409)
    assert "depend" in err["details"]["reason"]
    assert assert_ok(await client.get("/api/v1/workflow-executions")) == []


async def test_execute_twice_creates_independent_task_copies(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    execution1 = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    execution2 = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    tasks1 = assert_ok(
        await workflow_client.get(
            f"/api/v1/workflow-executions/{execution1['id']}/workflow-tasks"
        )
    )
    tasks2 = assert_ok(
        await workflow_client.get(
            f"/api/v1/workflow-executions/{execution2['id']}/workflow-tasks"
        )
    )
    assert len(tasks1) == len(tasks2) == 1
    assert tasks1[0]["id"] != tasks2[0]["id"]


# ---------- execute with tool mocks ----------


async def _create_tool_mock(
    client: AsyncClient,
    name: str = "auto approve",
    statuses: tuple[str, ...] = ("approved",),
) -> Any:
    """Register a mock of the built-in approval tool and return it."""
    return assert_ok(
        await client.post(
            "/api/v1/mcp-tool-mocks",
            json={
                "name": name,
                "toolName": "request_approval",
                "responses": [
                    {"kind": "structured", "value": {"status": s}} for s in statuses
                ],
            },
        ),
        status=201,
    )


async def _draft_workflow(client: AsyncClient) -> Any:
    """Generate a runnable ``draft`` workflow (one template, not published)."""
    skill = await create_skill(client)
    workflow = await generate_workflow(client, skill["id"])
    await add_template(client, workflow["id"])
    return workflow


async def test_execute_draft_workflow_snapshots_the_requested_mocks(
    workflow_client: AsyncClient,
) -> None:
    wf = await _draft_workflow(workflow_client)
    mock = await _create_tool_mock(workflow_client)
    body = assert_ok(
        await workflow_client.post(
            f"/api/v1/workflows/{wf['id']}/execute",
            json={"toolMockIds": [mock["id"]]},
            headers={"X-User-Roles": "developer"},
        ),
        status=201,
    )
    assert body["toolMocks"] == [
        {
            "mcpServerId": None,
            "toolName": "request_approval",
            "responses": [{"kind": "structured", "value": {"status": "approved"}}],
        }
    ]


async def test_execute_snapshot_survives_deleting_the_mock(
    workflow_client: AsyncClient,
) -> None:
    """The run keeps stubbing the tool after its mock record is gone."""
    wf = await _draft_workflow(workflow_client)
    mock = await _create_tool_mock(workflow_client)
    body = assert_ok(
        await workflow_client.post(
            f"/api/v1/workflows/{wf['id']}/execute",
            json={"toolMockIds": [mock["id"]]},
            headers={"X-User-Roles": "developer"},
        ),
        status=201,
    )
    assert_ok(await workflow_client.delete(f"/api/v1/mcp-tool-mocks/{mock['id']}"))
    reloaded = assert_ok(
        await workflow_client.get(f"/api/v1/workflow-executions/{body['id']}")
    )
    assert reloaded["toolMocks"] == body["toolMocks"]


async def test_execute_without_mocks_records_an_empty_list(
    workflow_client: AsyncClient,
) -> None:
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    body = assert_ok(
        await workflow_client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    assert body["toolMocks"] == []
    assert body["toolMockCalls"] == {}


async def test_execute_published_workflow_with_mocks_returns_409(
    workflow_client: AsyncClient,
) -> None:
    """A published run that quietly did nothing would be worse than no run."""
    skill = await create_skill(workflow_client)
    wf = await create_published_workflow(workflow_client, skill["id"])
    mock = await _create_tool_mock(workflow_client)
    err = assert_err(
        await workflow_client.post(
            f"/api/v1/workflows/{wf['id']}/execute",
            json={"toolMockIds": [mock["id"]]},
            headers={"X-User-Roles": "developer"},
        ),
        code="WORKFLOW_NOT_RUNNABLE",
        status=409,
    )
    assert "draft" in err["details"]["reason"]


async def test_execute_with_unknown_mock_id_returns_422(
    workflow_client: AsyncClient,
) -> None:
    """A missing mock must fail the run, not silently un-stub the tool."""
    wf = await _draft_workflow(workflow_client)
    err = assert_err(
        await workflow_client.post(
            f"/api/v1/workflows/{wf['id']}/execute",
            json={"toolMockIds": ["nope"]},
            headers={"X-User-Roles": "developer"},
        ),
        code="FOREIGN_KEY_VIOLATION",
        status=422,
    )
    assert err["details"]["entity"] == "MCPToolMock"
