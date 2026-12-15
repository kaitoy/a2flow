"""Endpoints for Workflow resources and for their design sessions.

Workflows are not created here — they are born from
``POST /agent-skills/{skill_id}/workflows`` ("Generate workflow", see
``routers/agent_skills.py``), which registers a draft and queues the design
run that generates its task templates. This router covers everything after that:
inspecting a workflow and its templates, editing name/description, publishing
it, deactivating it back to draft, and executing it. Editing (name/description,
task templates, discarding changes) requires ``developer``; publishing and
deactivating instead require ``reviewer`` — the two roles have disjoint write
access but the same read visibility, so a ``reviewer`` sees exactly what a
``developer`` sees before deciding whether to publish.

The *design session* is the LLM chat a workflow's task templates are produced
and refined in — the ADK session named by ``Workflow.session_id``. It is
identified by its workflow and served from this router's ``/messages``,
``/input`` and ``/stream`` sub-resources, mirroring a workflow execution's
sessions in ``routers/workflow_executions.py``: its turns are run by the server
(:mod:`services.session_runner`), and the chat only queues input and watches
them. Reading and watching it is shared by every ``developer`` and
``reviewer`` in the tenant (plus super admins and the workflow's creator);
driving it (``POST /input``) stays ``developer``-only, so — like a workflow
session — each message is attributed to the user who actually sent it.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlmodel.ext.asyncio.session import AsyncSession

from dependencies.auth import CurrentUserDep, CurrentUserIdDep, EffectiveRolesDep
from dependencies.authz import require_roles
from dependencies.context import (
    ApiMetaDep,
    FilterDep,
    PaginationDep,
    SortDep,
    TagFilterDep,
)
from dependencies.repository import DBSessionDep
from dependencies.service import (
    KnowledgeBaseServiceDep,
    WorkflowDesignServiceDep,
    WorkflowServiceDep,
    WorkflowTaskTemplateServiceDep,
)
from infrastructure import database
from models.execution_session import (
    ExecutionSession,
    SessionHistory,
    SessionInputCreate,
)
from models.knowledge import KnowledgeBaseIdsUpdate, KnowledgeBaseRead
from models.response import ApiResponse
from models.tag import TagIdsUpdate
from models.user import Role
from models.workflow import (
    ExecuteWorkflowRequest,
    WorkflowDesignSource,
    WorkflowInternalNotesUpdate,
    WorkflowRead,
    WorkflowUpdate,
)
from models.workflow_execution import WorkflowExecutionRead
from models.workflow_published_version import WorkflowVersionRead
from models.workflow_task_template import WorkflowTaskTemplateRead
from services.session_stream import SSE_HEADERS, stream_events

router = APIRouter(prefix="/workflows", tags=["workflows"])

#: Route dependency gating workflow writes behind the ``developer`` role.
_requires_developer = [Depends(require_roles(Role.developer))]

#: Route dependency gating publish/deactivate behind the ``reviewer`` role —
#: the one pair of write actions ``developer`` no longer performs.
_requires_reviewer = [Depends(require_roles(Role.reviewer))]

#: Route dependency gating the internal notes and the version history behind
#: the roles that design, review, or administer workflows -- the same set
#: :func:`services.workflow.prompt_hidden_from` reveals the prompts to.
_requires_staff_read = [
    Depends(require_roles(Role.admin, Role.developer, Role.reviewer))
]

#: Route dependency gating workflow execution behind the ``requester`` or
#: ``developer`` role. ``developer`` (and, via the ``super_admin`` bypass,
#: ``super_admin``) additionally unlocks executing ``draft`` workflows — see
#: ``WorkflowService.execute``.
_requires_execute = [Depends(require_roles(Role.requester, Role.developer))]


@router.get("", response_model=ApiResponse[list[WorkflowRead]])
async def list_workflows(
    service: WorkflowServiceDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    tags: TagFilterDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[WorkflowRead]]:
    """List Workflows, excluding ``draft`` ones for callers who cannot see them.

    Only a ``developer`` or ``reviewer`` (or ``super_admin``) may see a
    ``draft`` workflow at all -- it is hidden from the page for every other
    role -- see ``WorkflowService.list``.
    """
    items = await service.list(
        limit=pagination.limit,
        offset=pagination.offset,
        sort=sort.sort,
        filters=filters.filters,
        tag_ids=tags.tag_ids,
        caller_roles=caller_roles,
    )
    return ApiResponse(
        meta=meta, data=await service.to_read_many(items, caller_roles=caller_roles)
    )


@router.get("/{workflow_id}", response_model=ApiResponse[WorkflowRead])
async def get_workflow(
    workflow_id: str,
    service: WorkflowServiceDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Return a Workflow, raising HTTP 404 if it is a ``draft`` the caller
    may not see (see ``WorkflowService.get_for_read``).

    A caller who is neither a ``developer`` nor a ``reviewer`` reads a
    ``modified`` workflow through its published snapshot and sees its status
    as ``published`` — see ``WorkflowService.to_read``.
    """
    workflow = await service.get_for_read(workflow_id, caller_roles=caller_roles)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.get(
    "/{workflow_id}/task-templates",
    response_model=ApiResponse[list[WorkflowTaskTemplateRead]],
)
async def list_workflow_task_templates(
    workflow_id: str,
    service: WorkflowTaskTemplateServiceDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[WorkflowTaskTemplateRead]]:
    """Return the task templates belonging to the given Workflow.

    Raises HTTP 404 (``NotFoundError``) if the workflow does not exist, so
    callers can distinguish "no such workflow" from "workflow has no
    templates".

    A caller who is neither a ``developer`` nor a ``reviewer`` is served the
    templates recorded in the workflow's published snapshot whenever it is
    ``modified``, so unpublished edits stay inside the design session.
    """
    items = await service.list_for_workflow(
        workflow_id,
        limit=pagination.limit,
        offset=pagination.offset,
        sort=sort.sort,
        filters=filters.filters,
        caller_roles=caller_roles,
    )
    return ApiResponse(meta=meta, data=items)


@router.get("/{workflow_id}/messages", response_model=ApiResponse[SessionHistory])
async def get_design_session_messages(
    workflow_id: str,
    service: WorkflowServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[SessionHistory]:
    """Return the design session's chat history and the cursor to stream what follows from.

    Restricted to the tenant's developers and reviewers (plus super admins and
    the workflow's creator) -- a read, unlike ``POST /workflows/{id}/input``
    below, so ``reviewer`` is admitted alongside ``developer``. The history is
    keyed by the session owner (the workflow's ``createdBy``), so everyone
    opening the chat sees the one shared conversation rather than an empty,
    separate session, and each message carries the ``senderUserId`` recorded
    for it. While a turn is under way the history stops where it began, and the
    turn is replayed from ``GET /workflows/{id}/stream?after=<streamCursor>``.
    Empty when the ADK session has not been created yet. Raises HTTP 404 if the
    workflow does not exist.

    A read: a platform-scoped super_admin who has selected "All tenants"
    (``X-Tenant-Id: __all__``) can read this chat for a workflow in any
    tenant, not just the one they've picked -- see ``WorkflowServiceDep``
    and ``dependencies.auth.get_current_tenant_scope``. Sending input stays
    single-tenant, since driving the chat is a write.
    """
    history = await service.get_messages(
        workflow_id, caller=caller, caller_roles=caller_roles
    )
    return ApiResponse(meta=meta, data=history)


@router.post(
    "/{workflow_id}/input",
    response_model=ApiResponse[ExecutionSession],
    status_code=202,
)
async def send_design_session_input(
    workflow_id: str,
    data: SessionInputCreate,
    service: WorkflowServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[ExecutionSession]:
    """Queue a chat message, or a form's answer, for the design session's next turn.

    The turn itself runs on the server (:mod:`services.session_runner`), with
    the interactive design agent acting with the sender's authority; this
    returns as soon as the input is queued, and the turn reaches the chat
    through ``GET /workflows/{id}/stream``. Restricted to the tenant's
    developers (plus super admins and the workflow's creator); the turn's
    messages are attributed to the sender in the shared chat.

    409 ``SESSION_RUN_IN_PROGRESS`` when the session already has a turn queued
    or running -- another developer's, or the generation run's.
    """
    session = await service.send_design_input(
        workflow_id, data, caller=caller, caller_roles=caller_roles
    )
    return ApiResponse(meta=meta, data=session)


@router.get("/{workflow_id}/stream", include_in_schema=False)
async def stream_design_session(
    workflow_id: str,
    service: WorkflowServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    request: Request,
    db: DBSessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    """Stream the design session's AG-UI events after ``after``, until its turn ends.

    Whichever replica runs the turn, every viewer gets its events as they come;
    between turns the stream waits for the next one, sending keepalive
    comments. It ends after the turn's last event, and the client re-reads the
    history and subscribes again. Read access, like the history: a reviewer can
    watch the design being written without being able to drive it.

    The request's database session is closed once the caller is authorized:
    the stream reads through short sessions of its own, and an idle viewer must
    not pin a pooled connection (see ``infrastructure.database.get_session``).
    """
    session_id = await service.authorize_design_stream(
        workflow_id, caller=caller, caller_roles=caller_roles
    )
    await db.close()
    return StreamingResponse(
        stream_events(
            session_id,
            after,
            open_db=lambda: AsyncSession(database.engine),
            disconnected=request.is_disconnected,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.patch(
    "/{workflow_id}",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_developer,
)
async def update_workflow(
    workflow_id: str,
    body: WorkflowUpdate,
    service: WorkflowServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Apply a partial update to a Workflow.

    Changing ``generated_prompt`` is restricted to a ``super_admin``
    (HTTP 403 ``FORBIDDEN`` otherwise); every other field stays open to any
    caller who reaches this route.
    """
    workflow = await service.update(workflow_id, body, caller=caller)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.put(
    "/{workflow_id}/internal-notes",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_staff_read,
)
async def set_workflow_internal_notes(
    workflow_id: str,
    body: WorkflowInternalNotesUpdate,
    service: WorkflowServiceDep,
    user_id: CurrentUserIdDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Replace a workflow's internal notes.

    Open to an ``admin``, ``developer``, or ``reviewer`` -- the roles that can
    read the notes. The notes are not part of the design, so this never marks
    a published workflow ``modified``.
    """
    workflow = await service.update_internal_notes(
        workflow_id, body.internal_notes, user_id=user_id
    )
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.delete(
    "/{workflow_id}",
    response_model=ApiResponse[None],
    dependencies=_requires_developer,
)
async def delete_workflow(
    workflow_id: str,
    service: WorkflowServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    await service.delete(workflow_id)
    return ApiResponse(meta=meta, data=None)


@router.post(
    "/{workflow_id}/publish",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_reviewer,
)
async def publish_workflow(
    workflow_id: str,
    service: WorkflowDesignServiceDep,
    user_id: CurrentUserIdDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Publish a workflow, making it executable.

    Requires the ``reviewer`` role (or ``super_admin``) — ``developer`` alone
    no longer suffices. Freezes the current design into the workflow's
    published snapshot. Raises HTTP 409 (``WORKFLOW_NOT_RUNNABLE``) while
    generation is in flight, when the workflow has no task templates, or when
    it is already ``published`` and therefore has no changes to promote.
    """
    workflow = await service.publish(workflow_id, user_id=user_id)
    return ApiResponse(meta=meta, data=await service.to_read(workflow))


@router.post(
    "/{workflow_id}/generate-prompt",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_developer,
)
async def generate_workflow_prompt(
    workflow_id: str,
    service: WorkflowDesignServiceDep,
    user_id: CurrentUserIdDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Summarize the workflow's design conversation into its prompt.

    Overwrites the workflow's AI-generated prompt and returns the updated
    workflow; a ``published`` workflow becomes ``modified``. Raises HTTP 409
    (``WORKFLOW_PROMPT_NOT_GENERATABLE``) while generation is in flight or
    when there is no design conversation to summarize, and HTTP 502
    (``SUMMARIZATION_FAILED``) when the summarizer call fails.
    """
    workflow = await service.generate_prompt(workflow_id, user_id=user_id)
    return ApiResponse(meta=meta, data=await service.to_read(workflow))


@router.post(
    "/{workflow_id}/discard-changes",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_developer,
)
async def discard_workflow_changes(
    workflow_id: str,
    service: WorkflowServiceDep,
    user_id: CurrentUserIdDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Drop a modified workflow's edits, restoring its last published version.

    Rewrites the task templates from the snapshot taken at publish time and
    returns the workflow to ``published``. Raises HTTP 409
    (``WORKFLOW_NOT_MODIFIED``) when the workflow has no unpublished changes.
    """
    workflow = await service.discard_changes(workflow_id, user_id=user_id)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.get(
    "/{workflow_id}/versions",
    response_model=ApiResponse[list[WorkflowVersionRead]],
    dependencies=_requires_staff_read,
)
async def list_workflow_versions(
    workflow_id: str,
    service: WorkflowServiceDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[WorkflowVersionRead]]:
    """List every version the workflow was published as, newest first.

    Open to an ``admin``, ``developer``, or ``reviewer`` only; a ``requester``
    or ``approver`` gets HTTP 403, as the history is design detail they do not
    need to run or approve a workflow. Raises HTTP 404 when the workflow does not exist or is a ``draft`` the
    caller may not see.
    """
    items = await service.list_versions(
        workflow_id,
        caller_roles=caller_roles,
        limit=pagination.limit,
        offset=pagination.offset,
        sort=sort.sort,
        filters=filters.filters,
    )
    return ApiResponse(meta=meta, data=items)


@router.post(
    "/{workflow_id}/versions/{version}/restore",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_developer,
)
async def restore_workflow_version(
    workflow_id: str,
    version: int,
    service: WorkflowServiceDep,
    user_id: CurrentUserIdDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Restore a published version as the workflow's live design, without publishing it.

    A published workflow becomes ``modified`` (``published`` again when the
    latest version is restored); a ``draft`` one stays ``draft``. Raises HTTP
    404 when the version does not exist, and HTTP 409
    (``WORKFLOW_NOT_RUNNABLE``) while the design run is still in progress.
    """
    workflow = await service.restore_version(workflow_id, version, user_id=user_id)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.post(
    "/{workflow_id}/deactivate",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_reviewer,
)
async def deactivate_workflow(
    workflow_id: str,
    service: WorkflowServiceDep,
    user_id: CurrentUserIdDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    """Deactivate a workflow, returning it to draft.

    Requires the ``reviewer`` role (or ``super_admin``) — ``developer`` alone
    no longer suffices. Raises HTTP 409 (``WORKFLOW_NOT_DEACTIVATABLE``)
    unless the workflow is currently ``published`` or ``modified``.
    """
    workflow = await service.deactivate(workflow_id, user_id=user_id)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )


@router.post(
    "/{workflow_id}/execute",
    response_model=ApiResponse[WorkflowExecutionRead],
    status_code=201,
    dependencies=_requires_execute,
)
async def execute_workflow(
    workflow_id: str,
    service: WorkflowServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
    body: ExecuteWorkflowRequest | None = None,
) -> ApiResponse[WorkflowExecutionRead]:
    """Create a WorkflowExecution pre-filled with the workflow's task templates.

    ``published`` workflows can be executed by any caller who reaches this
    route. ``draft`` workflows can additionally be executed, but only by a
    caller holding the ``developer`` role (or ``super_admin``), for
    pre-publish testing (HTTP 409 ``WORKFLOW_NOT_RUNNABLE`` otherwise). The ADK
    session is created lazily on the first agent call, which starts executing
    immediately.

    A ``modified`` workflow runs its published snapshot unless the body sets
    ``designSource`` to ``live``, which runs the unpublished edits as a draft
    run instead. That is restricted to a ``developer`` (HTTP 403 ``FORBIDDEN``
    otherwise) and to a ``modified`` workflow (HTTP 409
    ``WORKFLOW_NOT_RUNNABLE`` otherwise).

    The body is optional. When it names ``toolMockIds``, the run stubs those
    tools instead of calling them; that is accepted only for a draft run
    (HTTP 409 ``WORKFLOW_NOT_RUNNABLE`` otherwise) and HTTP 422
    ``FOREIGN_KEY_VIOLATION`` when an id names no mock.
    """
    execution = await service.execute(
        workflow_id,
        caller=caller,
        caller_roles=caller_roles,
        tool_mock_ids=body.tool_mock_ids if body is not None else (),
        design_source=(
            body.design_source if body is not None else WorkflowDesignSource.published
        ),
    )
    return ApiResponse(meta=meta, data=execution)


@router.get(
    "/{workflow_id}/knowledge-bases",
    response_model=ApiResponse[list[KnowledgeBaseRead]],
)
async def list_workflow_knowledge_bases(
    workflow_id: str, service: KnowledgeBaseServiceDep, meta: ApiMetaDep
) -> ApiResponse[list[KnowledgeBaseRead]]:
    """Return the knowledge bases this workflow's agents may read.

    Only those the caller may see themselves are listed.
    """
    return ApiResponse(meta=meta, data=await service.workflow_links(workflow_id))


@router.put(
    "/{workflow_id}/knowledge-bases",
    response_model=ApiResponse[list[KnowledgeBaseRead]],
    dependencies=_requires_developer,
)
async def set_workflow_knowledge_bases(
    workflow_id: str,
    body: KnowledgeBaseIdsUpdate,
    service: KnowledgeBaseServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[KnowledgeBaseRead]]:
    """Replace the knowledge bases this workflow's agents may read.

    A live setting, not part of the published design: a run reads the links as
    they are when it looks something up, so changing them does not mark a
    published workflow ``modified``.
    """
    links = await service.set_workflow_links(workflow_id, body.knowledge_base_ids)
    return ApiResponse(meta=meta, data=links)


@router.put(
    "/{workflow_id}/tags",
    response_model=ApiResponse[WorkflowRead],
    dependencies=_requires_developer,
)
async def set_workflow_tags(
    workflow_id: str,
    body: TagIdsUpdate,
    service: WorkflowServiceDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[WorkflowRead]:
    workflow = await service.set_tags(workflow_id, body.tag_ids)
    return ApiResponse(
        meta=meta, data=await service.to_read(workflow, caller_roles=caller_roles)
    )
