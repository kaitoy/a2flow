"""A tenant whose admin has not set up its LLM is refused at the request.

In ``tenant_admin`` mode the tenant never runs on the platform's LLM, so until
the admin enters a model and a key every request that would start agent work
answers ``409 LLM_NOT_CONFIGURED`` instead of leaving that work to fail in the
background with no reason the user can act on.
"""

from google.adk.sessions import InMemorySessionService
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from models.tenant import LlmMode
from repositories.exceptions import LlmNotConfiguredError
from services.workflow_design import _crash_reason
from tests._envelope import assert_err, assert_ok
from tests._seed import set_llm_mode
from tests._workflow import (
    GENERATE_BODY,
    create_published_workflow,
    create_skill,
    generate_workflow,
    seed_design_transcript,
)


async def test_generating_a_workflow_is_refused(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
) -> None:
    """Refused before the workflow exists, not left stuck in ``generating``."""
    client, engine = workflow_client_with_engine
    skill = await create_skill(client)
    await set_llm_mode(engine, LlmMode.tenant_admin)

    response = await client.post(
        f"/api/v1/agent-skills/{skill['id']}/workflows", json=GENERATE_BODY
    )

    assert_err(response, code="LLM_NOT_CONFIGURED", status=409)
    assert assert_ok(await client.get("/api/v1/workflows")) == []


def test_a_design_job_that_meets_it_records_why() -> None:
    error = LlmNotConfiguredError()
    assert _crash_reason(error) == str(error)


async def test_generating_a_prompt_is_refused_not_a_failed_summary(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
    real_session_service: InMemorySessionService,
) -> None:
    client, engine = workflow_client_with_engine
    skill = await create_skill(client)
    wf = await generate_workflow(client, skill["id"])
    await seed_design_transcript(client, real_session_service, wf["id"])
    await set_llm_mode(engine, LlmMode.tenant_admin)

    response = await client.post(f"/api/v1/workflows/{wf['id']}/generate-prompt")

    assert_err(response, code="LLM_NOT_CONFIGURED", status=409)


async def test_executing_and_messaging_a_run_are_refused(
    workflow_client_with_engine: tuple[AsyncClient, AsyncEngine],
) -> None:
    client, engine = workflow_client_with_engine
    skill = await create_skill(client)
    wf = await create_published_workflow(client, skill["id"])
    execution = assert_ok(
        await client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    await set_llm_mode(engine, LlmMode.tenant_admin)

    assert_err(
        await client.post(f"/api/v1/workflows/{wf['id']}/execute"),
        code="LLM_NOT_CONFIGURED",
        status=409,
    )
    assert_err(
        await client.post(
            f"/api/v1/workflow-executions/{execution['id']}"
            f"/sessions/{execution['sessionId']}/input",
            json={"message": "hello"},
        ),
        code="LLM_NOT_CONFIGURED",
        status=409,
    )
