"""Deliberately tenant-unscoped lookups.

Code that runs outside FastAPI's request-scoped DI -- the ADK agent tools in
``infrastructure/*_tools.py`` and the background jobs in
``services/workflow_design.py`` / ``services/agent_skill_sync.py`` /
``services/knowledge_ingest.py`` -- opens
its own database session and has no ``CurrentTenantIdDep`` to construct a
tenant-scoped repository with. Each entry point is handed a single opaque id
(an ADK session id set when the run was dispatched, or a bare workflow_id /
skill_id already minted inside a tenant-scoped request) and must discover
which tenant that id belongs to before any other query can be tenant-scoped.

This module is the complete, audited list of every query in the codebase that
intentionally has no tenant_id predicate. Nothing outside this module should
read a TenantScoped row without one.
"""

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from models.agent_skill import AgentSkill
from models.execution_session import ExecutionSession
from models.knowledge import KnowledgeSource
from models.workflow import Workflow
from models.workflow_execution import WorkflowExecution


class NoTenantSessionError(Exception):
    """Raised when an agent tool's ADK session id maps to no known tenant."""


async def resolve_workflow_execution_tenant(
    db: AsyncSession, session_id: str
) -> tuple[str, str] | None:
    """Return ``(workflow_execution_id, tenant_id)`` for an ADK session id, or ``None``.

    Any session of the run resolves: the main session through
    ``WorkflowExecution.session_id``, and a branch session forked from it
    through its :class:`models.execution_session.ExecutionSession` row. Every
    execution-side tool maps its session to the run this way, so a branch
    session is recognized as part of the run everywhere at once.
    """
    stmt = (
        select(WorkflowExecution.id, WorkflowExecution.tenant_id)
        .where(col(WorkflowExecution.session_id) == session_id)
        .limit(1)
    )
    row = (await db.exec(stmt)).first()
    if row is not None:
        return row[0], row[1]
    branch = (
        select(ExecutionSession.workflow_execution_id, ExecutionSession.tenant_id)
        .where(col(ExecutionSession.id) == session_id)
        .limit(1)
    )
    found = (await db.exec(branch)).first()
    # A design session's row belongs to a workflow, not a run.
    if found is None or found[0] is None:
        return None
    return found[0], found[1]


async def resolve_workflow_design_tenant(
    db: AsyncSession, session_id: str
) -> tuple[str, str] | None:
    """Return ``(workflow_id, tenant_id)`` for a design session's ADK id, or ``None``."""
    stmt = (
        select(Workflow.id, Workflow.tenant_id)
        .where(col(Workflow.session_id) == session_id)
        .limit(1)
    )
    row = (await db.exec(stmt)).first()
    return (row[0], row[1]) if row is not None else None


async def resolve_agent_run_tenant(db: AsyncSession, session_id: str) -> str | None:
    """Return the tenant_id owning an ADK session id, run or design alike.

    Agent tools that only need the tenant -- not the WorkflowExecution primary key
    -- must accept both kinds of run: an execution run keys its ADK session on a
    :class:`models.workflow_execution.WorkflowExecution`, while workflow generation
    and the design chat key theirs on the design session of a
    :class:`models.workflow.Workflow`. Resolving through only one of the two
    makes the tool fail outright in the other phase.

    Use this for tenant-only tools such as
    :func:`infrastructure.mcp_tools.list_mcp_tools`. Tools that enforce
    something against the run's tasks (``call_mcp_tool``) still need the
    WorkflowExecution id and must keep using
    :func:`resolve_workflow_execution_tenant`.

    Args:
        db: The database session to resolve against.
        session_id: The ADK session id of the current run.

    Returns:
        The owning tenant_id, or ``None`` when the id matches neither a
        WorkflowExecution nor a Workflow.
    """
    resolved = await resolve_workflow_execution_tenant(db, session_id)
    if resolved is not None:
        return resolved[1]
    design = await resolve_workflow_design_tenant(db, session_id)
    return design[1] if design is not None else None


async def resolve_workflow_tenant(db: AsyncSession, workflow_id: str) -> str | None:
    """Return the tenant_id of a Workflow, or ``None`` if it does not exist."""
    stmt = select(Workflow.tenant_id).where(Workflow.id == workflow_id)
    return (await db.exec(stmt)).first()


async def resolve_agent_skill_tenant(db: AsyncSession, skill_id: str) -> str | None:
    """Return the tenant_id of an AgentSkill, or ``None`` if it does not exist."""
    stmt = select(AgentSkill.tenant_id).where(AgentSkill.id == skill_id)
    return (await db.exec(stmt)).first()


async def resolve_knowledge_source_tenant(
    db: AsyncSession, source_id: str
) -> str | None:
    """Return the tenant_id of a KnowledgeSource, or ``None`` if it does not exist."""
    stmt = select(KnowledgeSource.tenant_id).where(KnowledgeSource.id == source_id)
    return (await db.exec(stmt)).first()
