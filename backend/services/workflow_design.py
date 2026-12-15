"""Workflow generation ("Generate workflow") and publication use cases.

``WorkflowDesignService.generate`` registers a draft Workflow synchronously,
minting the id of the design session it will be designed in;
:func:`start_workflow_generation` then queues the prompt as that session's
first input. The design run itself is a full agent run against an LLM, so it
must not hold the HTTP request open: the session runner
(:mod:`services.session_runner`) drives the ``initial_design`` agent on it like
any other design-session turn, streaming it to the design chat, and calls
:func:`finish_workflow_generation` once it ends.

``WorkflowDesignService.publish`` gates execution: it freezes the current
design into a ``WorkflowPublishedVersion`` snapshot and marks the workflow
``published``. Later edits move it to ``modified`` and keep running against
that snapshot until it is published again. Publishing runs no LLM of its own —
re-summarizing the design conversation is a separate, user-triggered step
(``WorkflowDesignService.generate_prompt``).
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence

from ag_ui.core import RunErrorEvent
from google.adk.sessions import BaseSessionService

from infrastructure.agent import (
    tenant_app_name,
)
from infrastructure.llm_settings import LlmSettingsResolver
from infrastructure.secret_cipher import get_secret_cipher
from infrastructure.summarizer import (
    build_design_transcript,
    describe_design_transcript,
    summarize_design_transcript,
)
from models.notification import NotificationCreate, NotificationType
from models.workflow import (
    Workflow,
    WorkflowCreate,
    WorkflowRead,
    WorkflowStatus,
    WorkflowUpdate,
)
from models.workflow_published_version import dump_templates, snapshot_template
from repositories.agent_skill import AgentSkillRepository
from repositories.exceptions import (
    ForeignKeyViolationError,
    LlmNotConfiguredError,
    NotFoundError,
    SkillNotReadyError,
    SummarizationFailedError,
    WorkflowNotRunnableError,
    WorkflowPromptNotGeneratableError,
)
from repositories.execution_session import ExecutionSessionRepository
from repositories.knowledge import KnowledgeBaseRepository
from repositories.workflow import WorkflowRepository
from repositories.workflow_published_version import WorkflowPublishedVersionRepository
from repositories.workflow_task_template import (
    MAX_TASK_TEMPLATES,
    WorkflowTaskTemplateRepository,
)
from services.session_inputs import SessionInput
from services.session_queue import queue_input
from services.workflow import build_workflow_read

logger = logging.getLogger(__name__)

#: Signature of the summarizer, injectable for tests: the transcript, and the
#: tenant's LLM as the keyword ``llm``.
Summarizer = Callable[..., Awaitable[str]]

#: Failure reason recorded when the run completed without registering anything.
NO_TASK_TEMPLATES_REASON = "The design run registered no task templates."

#: Failure reason recorded when no runnable revision of the skill is on disk.
SKILL_NOT_READY_REASON = "The agent skill has no usable published revision."

#: Failure reason recorded when the workflow or its skill has vanished.
MISSING_RECORD_REASON = "The workflow or its agent skill no longer exists."

#: Failure reason recorded for a crash with no more specific classification.
UNEXPECTED_FAILURE_REASON = (
    "The design run failed unexpectedly. Check the server log for details."
)


def _agent_run_failed_reason(code: str | None) -> str:
    """Return the reason to record when the design agent reports a run error.

    The event's ``message`` is the raw text the model provider produced, so it
    is logged server-side only — the row keeps a fixed summary plus the event's
    coarse ``code`` (``EXECUTION_ERROR``, ``EXECUTION_TIMEOUT``, ...), which
    names the failure class without putting the provider's wording in the UI.

    Args:
        code: The ``RunErrorEvent`` code, or ``None`` when it carries none.

    Returns:
        The summary to store as the workflow's ``generation_error``.
    """
    suffix = f" ({code})" if code else ""
    return f"The design agent run failed{suffix}. Check the server log for details."


def _crash_reason(exc: Exception) -> str:
    """Return the reason to record for an exception raised by the design run.

    Failures the user can act on get a message naming what to fix; anything
    else gets a fixed summary, leaving the raw exception text to the log.

    Args:
        exc: The exception that ended the run.

    Returns:
        The summary to store as the workflow's ``generation_error``.
    """
    if isinstance(exc, SkillNotReadyError):
        return SKILL_NOT_READY_REASON
    if isinstance(exc, LlmNotConfiguredError):
        # Its message is written for the user: who fixes it, and where.
        return str(exc)
    if isinstance(exc, NotFoundError):
        return MISSING_RECORD_REASON
    return UNEXPECTED_FAILURE_REASON


class WorkflowDesignService:
    """Registers draft workflows from skills and publishes adjusted designs."""

    def __init__(
        self,
        workflows: WorkflowRepository,
        skills: AgentSkillRepository,
        templates: WorkflowTaskTemplateRepository,
        versions: WorkflowPublishedVersionRepository,
        knowledge_bases: KnowledgeBaseRepository,
        llms: LlmSettingsResolver,
        session_service: BaseSessionService,
        app_name: str,
        summarize: Summarizer | None = None,
    ) -> None:
        """Initialize the service.

        Args:
            workflows: Repository providing Workflow persistence.
            skills: Repository providing AgentSkill persistence.
            templates: Repository providing WorkflowTaskTemplate persistence.
            versions: Repository storing the published-design snapshot written by
                :meth:`publish`.
            knowledge_bases: The caller's tag-scoped KnowledgeBase repository,
                linking a generated workflow to the knowledge bases picked
                for it; a hidden one is rejected like a missing one.
            llms: Resolver of the LLM the workflow's tenant summarizes on.
            session_service: ADK session store, read by
                :meth:`generate_prompt` to build the design transcript.
            app_name: ADK application name keying sessions in the store.
            summarize: One-shot summarizer turning the transcript into the
                workflow's ``generated_prompt``; injectable for tests.
                Defaults to :func:`~infrastructure.summarizer.summarize_design_transcript`,
                resolved here rather than as a parameter default so a test that
                monkeypatches the module attribute reaches the service the
                request-scoped factory builds.
        """
        self._workflows = workflows
        self._skills = skills
        self._templates = templates
        self._versions = versions
        self._knowledge_bases = knowledge_bases
        self._llms = llms
        self._session_service = session_service
        self._app_name = app_name
        self._summarize = summarize or summarize_design_transcript

    async def generate(
        self,
        skill_id: str,
        name: str,
        *,
        user_id: str,
        knowledge_base_ids: Sequence[str] = (),
    ) -> Workflow:
        """Register a draft Workflow, with its design session, for a skill.

        Creates the workflow in ``generating`` status, minting the id of the
        design session it will be designed in and pinning it to the skill's
        current published revision, then returns; the caller queues the design
        run with :func:`start_workflow_generation` to fill in the task
        templates. The prompt itself is not stored — it becomes the design
        session's first chat message. The workflow also inherits the skill's
        tag attachments as a one-time copy at creation time; the two records'
        tags are independent from then on. ``knowledge_base_ids`` are linked
        before this returns, so the design run can consult them.

        Args:
            skill_id: Identifier of the skill to generate a workflow from.
            name: Unique name of the new workflow.
            user_id: ID of the user generating the workflow.
            knowledge_base_ids: Knowledge bases to link the new workflow to.

        Returns:
            The created Workflow (status ``generating``).

        Raises:
            NotFoundError: If no skill exists with the given ID.
            SkillNotReadyError: If the skill has no published revision yet.
            LlmNotConfiguredError: If the tenant has no LLM to design it with.
            UniqueViolationError: If a workflow with ``name`` already exists.
            ForeignKeyViolationError: If a knowledge base id names none the
                caller can see.
        """
        skill = await self._skills.get(skill_id)
        if skill is None:
            raise NotFoundError("AgentSkill", skill_id)
        if skill.commit_sha is None:
            raise SkillNotReadyError(skill.id)
        # Refused here rather than left to fail in the background job.
        await self._llms.ensure_configured(skill.tenant_id)
        # Checked up front: the workflow is committed before it can be linked,
        # and a bad id must not leave a workflow stuck in ``generating``.
        for kb_id in knowledge_base_ids:
            if await self._knowledge_bases.get(kb_id) is None:
                raise ForeignKeyViolationError("KnowledgeBase", kb_id)
        # Capture before the commits below: each commit on the shared request
        # session expires loaded instances, and a plain attribute read on an
        # expired instance fails outside an explicit refresh.
        commit_sha = skill.commit_sha

        workflow = await self._workflows.create(
            WorkflowCreate(
                name=name,
                agent_skill_id=skill_id,
                session_id=str(uuid.uuid4()),
                agent_skill_commit_sha=commit_sha,
            ),
            user_id=user_id,
        )
        workflow_id = workflow.id
        tag_ids = await self._skills.tag_ids_for(skill_id)
        if tag_ids:
            await self._workflows.set_tags(workflow_id, tag_ids)
        if knowledge_base_ids:
            await self._knowledge_bases.replace_workflow_links(
                workflow_id, knowledge_base_ids
            )
        await self._workflows.set_status(
            workflow_id, WorkflowStatus.generating, user_id=user_id
        )
        # Re-read after the last commit: each commit on the shared request
        # session expires loaded instances, and serializing an expired one
        # outside the request's greenlet context would fail.
        created = await self._workflows.get(workflow_id)
        if created is None:  # pragma: no cover - just created above
            raise NotFoundError("Workflow", workflow_id)
        return created

    async def to_read(self, workflow: Workflow) -> WorkflowRead:
        """Project one Workflow into its API read view, attaching its tags.

        Shares :func:`services.workflow.build_workflow_read` with
        :class:`services.workflow.WorkflowService` so a workflow serializes
        identically whichever service returned it.

        Args:
            workflow: The persisted workflow to project.

        Returns:
            The read view, with tag ids attached.
        """
        return await build_workflow_read(self._workflows, workflow)

    async def publish(self, workflow_id: str, *, user_id: str) -> Workflow:
        """Publish a workflow, making it executable.

        Requires the design to be settled and worth promoting: generation must
        not be in flight, at least one task template must exist, and the
        workflow must not already be ``published`` — an in-sync snapshot has
        nothing new to freeze, so re-publishing it is rejected rather than
        rewritten. Editing a published workflow moves it to ``modified``, which
        publishes again normally. No LLM runs here — the
        ``generated_prompt`` is whatever the initial generation job wrote
        or the user last produced through :meth:`generate_prompt`, so
        publishing is a pure snapshot-and-promote step.

        The workflow's name, description, effective prompt (the user's
        ``prompt`` override if set, else its ``generated_prompt`` — see
        :attr:`~models.workflow.Workflow.effective_prompt`), and full
        task-template list are frozen into a new ``WorkflowPublishedVersion``
        snapshot, numbered one past the previous one; earlier snapshots stay
        in the workflow's version history. Runs started while the workflow
        is ``modified`` use that snapshot instead of the live templates, so a
        published design keeps executing exactly as it was approved.

        Args:
            workflow_id: Identifier of the workflow to publish.
            user_id: ID of the user publishing the workflow.

        Returns:
            The published Workflow.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            WorkflowNotRunnableError: If generation is still in progress, the
                workflow is already ``published`` (its snapshot is in sync, so
                re-publishing would only rewrite it with identical content), or
                it has no task templates.
        """
        workflow = await self._workflows.get(workflow_id)
        if workflow is None:
            raise NotFoundError("Workflow", workflow_id)
        if workflow.status is WorkflowStatus.generating:
            raise WorkflowNotRunnableError(
                workflow_id, "the design run is still in progress"
            )
        if workflow.status is WorkflowStatus.published:
            raise WorkflowNotRunnableError(
                workflow_id, "it is already published with no changes to promote"
            )
        # Capture before the commits below: each commit on the shared request
        # session expires loaded instances, and a plain attribute read on an
        # expired instance fails outside an explicit refresh.
        name = workflow.name
        description = workflow.description
        effective_prompt = workflow.effective_prompt
        templates = await self._templates.list(
            limit=MAX_TASK_TEMPLATES, offset=0, workflow_id=workflow_id
        )
        if not templates:
            raise WorkflowNotRunnableError(workflow_id, "it has no task templates")

        await self._versions.create(
            workflow_id,
            name=name,
            description=description,
            prompt=effective_prompt,
            templates=dump_templates(
                [snapshot_template(t) for t in templates],
            ),
            user_id=user_id,
        )
        return await self._workflows.set_status(
            workflow_id,
            WorkflowStatus.published,
            user_id=user_id,
        )

    async def generate_prompt(self, workflow_id: str, *, user_id: str) -> Workflow:
        """Re-summarize a workflow's design conversation into its prompt.

        The on-demand half of the AI summary: the initial generation job writes
        ``generated_prompt`` once, and this method rewrites it whenever the
        user asks for it — after adjusting the task templates through the design chat,
        for instance. The summary is persisted immediately, so the caller gets
        back a workflow that already carries it.

        Editing a ``published`` workflow moves it to ``modified`` (a run using
        the workflow's ``prompt`` fallback would otherwise drift from the

        published snapshot), exactly as a ``PATCH`` of the same field does.

        Args:
            workflow_id: Identifier of the workflow to summarize.
            user_id: ID of the user requesting the summary.

        Returns:
            The updated Workflow, carrying the fresh ``generated_prompt``.

        Raises:
            NotFoundError: If no workflow exists with the given ID.
            WorkflowPromptNotGeneratableError: If generation is still in
                progress, or the workflow has no design conversation to
                summarize.
            LlmNotConfiguredError: If the tenant has no LLM to summarize with.
            SummarizationFailedError: If the summarizer LLM call fails.
        """
        workflow = await self._workflows.get(workflow_id)
        if workflow is None:
            raise NotFoundError("Workflow", workflow_id)
        if workflow.status is WorkflowStatus.generating:
            raise WorkflowPromptNotGeneratableError(
                workflow_id, "its task templates are still generating"
            )
        transcript = await self._design_transcript(workflow_id)
        if not transcript:
            raise WorkflowPromptNotGeneratableError(
                workflow_id, "it has no design conversation to summarize"
            )
        try:
            llm = await self._llms.resolve(workflow.tenant_id)
            summary = await self._summarize(transcript, llm=llm)
        except LlmNotConfiguredError:
            # The tenant's to fix, not a failed summary: let its own 409 through.
            raise
        except Exception as e:
            raise SummarizationFailedError(workflow_id, str(e)) from e

        await self._workflows.update(
            workflow_id,
            WorkflowUpdate(generated_prompt=summary),
            user_id=user_id,
        )
        await self._workflows.mark_modified(workflow_id, user_id=user_id)
        # Re-read after the status commit: it expires the instance returned
        # above, and serializing an expired one outside the request's greenlet
        # context would fail.
        updated = await self._workflows.get(workflow_id)
        if updated is None:  # pragma: no cover - just updated above
            raise NotFoundError("Workflow", workflow_id)
        return updated

    async def _design_transcript(self, workflow_id: str) -> str:
        """Return the workflow's design conversation as plain text.

        Args:
            workflow_id: Identifier of the workflow whose conversation to read.

        Returns:
            The transcript, or an empty string when the workflow does not exist
            or its design session's ADK session has not been created yet.
        """
        workflow = await self._workflows.get(workflow_id)
        if workflow is None:
            return ""
        session = await self._session_service.get_session(
            app_name=tenant_app_name(self._app_name, workflow.tenant_id),
            user_id=workflow.created_by,
            session_id=workflow.session_id,
        )
        if session is None:
            return ""
        return build_design_transcript(session.events)


async def start_workflow_generation(
    sessions: ExecutionSessionRepository,
    workflow_id: str,
    prompt: str,
    *,
    session_id: str,
    user_id: str,
    session_service: BaseSessionService,
    app_name: str,
) -> None:
    """Queue a newly generated workflow's design run on its design session. Never raises.

    The second half of "Generate workflow", once
    :meth:`WorkflowDesignService.generate` has registered the workflow:
    ``prompt`` becomes the design session's first message, and the session
    runner (:mod:`services.session_runner`) runs the ``initial_design`` agent on
    it like any other design turn -- so whoever has the design chat open sees
    the templates being written, and a process that dies mid-run is resumed.
    When the turn ends, the runner calls :func:`finish_workflow_generation`.
    A run that cannot be queued is failed through it at once: the workflow is
    already registered as ``generating``, and no turn would ever finish it.

    Args:
        sessions: Repository holding the workflow's design-session row, scoped
            to its tenant.
        workflow_id: Identifier of the workflow to design.
        prompt: The user's request to break into task templates.
        session_id: The workflow's design session.
        user_id: ID of the user generating the workflow; the run's tools act
            with their authority.
        session_service: ADK session store, for recording a failure.
        app_name: Base ADK application name (see :func:`tenant_app_name`).
    """
    try:
        await sessions.ensure_design(
            workflow_id=workflow_id, session_id=session_id, user_id=user_id
        )
        if not await queue_input(
            sessions,
            session_id,
            SessionInput(kind="generation", text=prompt, acting_user_id=user_id),
            user_id=user_id,
        ):
            raise RuntimeError(f"the design session {session_id} is already busy")
    except Exception as exc:
        await finish_workflow_generation(
            workflow_id,
            user_id=user_id,
            session_service=session_service,
            app_name=app_name,
            crash=exc,
        )


async def finish_workflow_generation(
    workflow_id: str,
    *,
    user_id: str,
    session_service: BaseSessionService,
    app_name: str,
    run_error: RunErrorEvent | None = None,
    crash: Exception | None = None,
) -> None:
    """Record how a workflow's generation run ended. Never raises.

    Called by the session runner once the generation turn queued by
    :func:`start_workflow_generation` is over. A run that went well is
    summarized into the workflow's ``generated_prompt``, gets a short
    requester-facing ``description`` (unless one was already typed in), moves
    to ``draft``, and raises a ``workflow_draft_ready`` notification for the
    workflow's owner.

    Anything else lands on the row as ``status=failed`` plus a reason (which the
    admin UI and the design chat both show) and raises a
    ``workflow_generation_failed`` notification for ``user_id``: the agent could
    not be resolved (``crash``), it reported an error (``run_error`` --
    ``ADKAgent`` turns an LLM failure into a ``RunErrorEvent`` rather than
    raising), or it finished without registering a template. A run that errored
    is failed even if it registered templates first: a half-designed workflow
    handed over as ``draft`` would misreport itself as complete. The templates
    and the design conversation survive either way, so the user can carry on in
    the design chat or generate again. Recorded reasons are fixed summaries;
    the raw provider/exception text is logged server-side only.

    Args:
        workflow_id: Identifier of the generated workflow.
        user_id: ID of the user who triggered the generation.
        session_service: ADK session store holding the design conversation.
        app_name: Base ADK application name (see :func:`tenant_app_name`).
        run_error: The first error the run reported, if any.
        crash: The exception that kept the run from starting or finishing.
    """
    from sqlmodel.ext.asyncio.session import AsyncSession

    from infrastructure import database
    from repositories.agent_skill import SqlAgentSkillRepository
    from repositories.mcp_server import SqlMCPServerRepository
    from repositories.tenant_bootstrap import resolve_workflow_tenant
    from repositories.workflow import SqlWorkflowRepository
    from repositories.workflow_task_template import SqlWorkflowTaskTemplateRepository
    from services.notification_dispatch import build_notification_dispatcher

    async with AsyncSession(database.engine, expire_on_commit=False) as db:
        tenant_id = await resolve_workflow_tenant(db, workflow_id)
    if tenant_id is None:
        logger.warning(
            "Plan generation for workflow %s failed: workflow not found.",
            workflow_id,
        )
        return

    async def _set_failed(reason: str) -> None:
        """Record the failure on the workflow and notify the triggering user.

        Every failure path funnels through here, so the row and the bell stay
        in step. The notification is addressed to ``user_id`` rather than the
        workflow's ``created_by`` because the workflow row may be exactly what
        could not be loaded; the two are the same person in practice.

        Args:
            reason: Summarized failure reason to store and show. Raw failure
                text belongs in the log, not here.
        """
        async with AsyncSession(database.engine, expire_on_commit=False) as db:
            workflows = SqlWorkflowRepository(
                db,
                SqlAgentSkillRepository(db, tenant_id=tenant_id),
                tenant_id=tenant_id,
            )
            await workflows.set_status(
                workflow_id,
                WorkflowStatus.failed,
                generation_error=reason,
                user_id=user_id,
            )
            try:
                await build_notification_dispatcher(db, tenant_id=tenant_id).create(
                    NotificationCreate(
                        user_id=user_id,
                        type=NotificationType.workflow_generation_failed,
                        title="Workflow generation failed",
                        body=reason,
                        workflow_id=workflow_id,
                    ),
                    user_id=user_id,
                )
            except Exception:
                logger.exception(
                    "failed to create workflow_generation_failed notification "
                    "for workflow %s",
                    workflow_id,
                )

    try:
        if crash is not None:
            raise crash
        if run_error is not None:
            logger.warning(
                "The design run of workflow %s reported %s: %s",
                workflow_id,
                run_error.code or "an error",
                run_error.message,
            )
            await _set_failed(_agent_run_failed_reason(run_error.code))
            return

        async with AsyncSession(database.engine, expire_on_commit=False) as db:
            skills = SqlAgentSkillRepository(db, tenant_id=tenant_id)
            workflow = await SqlWorkflowRepository(db, skills, tenant_id=tenant_id).get(
                workflow_id
            )
            if workflow is None:
                raise NotFoundError("Workflow", workflow_id)
            session_id = workflow.session_id
            owner_id = workflow.created_by
            templates = await SqlWorkflowTaskTemplateRepository(
                db,
                SqlWorkflowRepository(db, skills, tenant_id=tenant_id),
                SqlMCPServerRepository(db, tenant_id=tenant_id),
                tenant_id=tenant_id,
            ).list(limit=1, offset=0, workflow_id=workflow_id)
            if templates:
                llm = await LlmSettingsResolver(db, get_secret_cipher()).resolve(
                    tenant_id
                )
        if not templates:
            await _set_failed(NO_TASK_TEMPLATES_REASON)
            return

        session = await session_service.get_session(
            app_name=tenant_app_name(app_name, tenant_id),
            user_id=owner_id,
            session_id=session_id,
        )
        transcript = build_design_transcript(session.events) if session else ""
        generated_prompt: str | None
        try:
            generated_prompt = await summarize_design_transcript(transcript, llm=llm)
        except Exception:
            logger.warning(
                "Failed to summarize the design conversation of workflow %s; "
                "falling back to the transcript head.",
                workflow_id,
                exc_info=True,
            )
            generated_prompt = transcript[:2000].rstrip() or None
        description: str | None
        try:
            description = await describe_design_transcript(transcript, llm=llm)
        except Exception:
            # No transcript fallback here: the transcript is exactly what a
            # requester must not be shown, so a failure leaves it empty.
            logger.warning(
                "Failed to describe workflow %s; leaving its description empty.",
                workflow_id,
                exc_info=True,
            )
            description = None

        async with AsyncSession(database.engine, expire_on_commit=False) as db:
            workflows = SqlWorkflowRepository(
                db,
                SqlAgentSkillRepository(db, tenant_id=tenant_id),
                tenant_id=tenant_id,
            )
            await workflows.set_status(
                workflow_id,
                WorkflowStatus.draft,
                generated_prompt=generated_prompt,
                description=description,
                user_id=user_id,
            )
            try:
                await build_notification_dispatcher(db, tenant_id=tenant_id).create(
                    NotificationCreate(
                        user_id=owner_id,
                        type=NotificationType.workflow_draft_ready,
                        title="Workflow draft ready",
                        body="The initial task list has been generated. "
                        "Review it, adjust it if needed, and publish the workflow.",
                        workflow_id=workflow_id,
                    ),
                    user_id=user_id,
                )
            except Exception:
                logger.exception(
                    "failed to create workflow_draft_ready notification "
                    "for workflow %s",
                    workflow_id,
                )
    except Exception as exc:
        logger.warning(
            "Plan generation for workflow %s failed: %s",
            workflow_id,
            exc,
            exc_info=True,
        )
        try:
            await _set_failed(_crash_reason(exc))
        except Exception:
            logger.exception(
                "failed to record generation failure on workflow %s", workflow_id
            )
