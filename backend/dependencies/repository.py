"""Per-request repository dependencies backed by the database session.

Wires each repository to the request-scoped ``AsyncSession``. Repositories that
enforce foreign-key relationships receive the repositories they validate against
as further dependencies (e.g. workflows depend on agent skills).
"""

from typing import Annotated

from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.database import get_session
from repositories.agent_skill import AgentSkillRepository, SqlAgentSkillRepository
from repositories.approval import ApprovalRepository, SqlApprovalRepository
from repositories.auth_session import AuthSessionRepository, SqlAuthSessionRepository
from repositories.data_record import DataRecordRepository, SqlDataRecordRepository
from repositories.data_schema import DataSchemaRepository, SqlDataSchemaRepository
from repositories.effective_roles import (
    EffectiveRoleRepository,
    SqlEffectiveRoleRepository,
)
from repositories.execution_session import (
    ExecutionSessionRepository,
    SqlExecutionSessionRepository,
)
from repositories.impersonation_event import (
    ImpersonationEventRepository,
    SqlImpersonationEventRepository,
)
from repositories.input_request import (
    InputRequestRepository,
    SqlInputRequestRepository,
)
from repositories.knowledge import (
    KnowledgeBaseRepository,
    SqlKnowledgeBaseRepository,
    SqlKnowledgePageRepository,
    SqlKnowledgeSourceRepository,
)
from repositories.mcp_ca import (
    McpCertificateAuthorityRepository,
    SqlMcpCertificateAuthorityRepository,
)
from repositories.mcp_elicitation import (
    MCPElicitationRepository,
    SqlMCPElicitationRepository,
)
from repositories.mcp_server import MCPServerRepository, SqlMCPServerRepository
from repositories.mcp_tool_certificate import (
    McpToolCertificateRepository,
    SqlMcpToolCertificateRepository,
)
from repositories.mcp_tool_invocation import (
    McpToolInvocationRepository,
    SqlMcpToolInvocationRepository,
)
from repositories.mcp_tool_mock import MCPToolMockRepository, SqlMcpToolMockRepository
from repositories.message_meta import MessageMetaRepository, SqlMessageMetaRepository
from repositories.metrics import MetricsRepository, SqlMetricsRepository
from repositories.notification import NotificationRepository, SqlNotificationRepository
from repositories.outbound_email import (
    OutboundEmailRepository,
    SqlOutboundEmailRepository,
)
from repositories.personal_access_token import (
    PersonalAccessTokenRepository,
    SqlPersonalAccessTokenRepository,
)
from repositories.secret import SecretRepository, SqlSecretRepository
from repositories.session_file import SessionFileRepository, SqlSessionFileRepository
from repositories.system_settings import (
    SqlSystemSettingsRepository,
    SystemSettingsRepository,
)
from repositories.tag import SqlTagRepository, TagRepository
from repositories.tenant import SqlTenantRepository, TenantRepository
from repositories.user import SqlUserRepository, UserRepository
from repositories.user_avatar import SqlUserAvatarRepository, UserAvatarRepository
from repositories.user_group import SqlUserGroupRepository, UserGroupRepository
from repositories.workflow import SqlWorkflowRepository, WorkflowRepository
from repositories.workflow_execution import (
    SqlWorkflowExecutionRepository,
    WorkflowExecutionRepository,
)
from repositories.workflow_published_version import (
    SqlWorkflowPublishedVersionRepository,
    WorkflowPublishedVersionRepository,
)
from repositories.workflow_task import SqlWorkflowTaskRepository, WorkflowTaskRepository
from repositories.workflow_task_template import (
    SqlWorkflowTaskTemplateRepository,
    WorkflowTaskTemplateRepository,
)

from .auth import AccessTagIdsDep, CurrentTenantIdDep, CurrentTenantScopeDep

DBSessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_agent_skill_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep, access_tag_ids: AccessTagIdsDep
) -> AgentSkillRepository:
    """Create an AgentSkillRepository backed by the current database session.

    Restricted to the skills the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`.
    """
    return SqlAgentSkillRepository(
        db, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


AgentSkillRepositoryDep = Annotated[
    AgentSkillRepository, Depends(get_agent_skill_repository)
]


def get_agent_skill_lookup(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> AgentSkillRepository:
    """Create an AgentSkillRepository that ignores the caller's access-control tags.

    For resolving a skill *on behalf of* a workflow or an execution -- running
    a workflow, driving its design session, continuing a run's chat -- where the
    caller has already been authorized against the workflow or execution
    itself. Restricting the skill lookup there would break a run for a
    requester or approver who merely lacks the skill's tag, which the
    "management API only" rule of :mod:`models.tag` does not intend. Managing
    the skill in its own right (its CRUD, sync, and generating a workflow from
    it) keeps using the restricted :data:`AgentSkillRepositoryDep`.
    """
    return SqlAgentSkillRepository(db, tenant_id=tenant_id)


AgentSkillLookupDep = Annotated[AgentSkillRepository, Depends(get_agent_skill_lookup)]


def get_auth_session_repository(db: DBSessionDep) -> AuthSessionRepository:
    """Create an AuthSessionRepository backed by the current database session."""
    return SqlAuthSessionRepository(db)


AuthSessionRepositoryDep = Annotated[
    AuthSessionRepository, Depends(get_auth_session_repository)
]


def get_mcp_server_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep, access_tag_ids: AccessTagIdsDep
) -> MCPServerRepository:
    """Create an MCPServerRepository backed by the current database session.

    Restricted to the servers the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`. That restriction reaches the
    task-template repository too, which checks each new tool binding with
    ``get``, so a developer cannot bind a server they could not open.
    Collaborators that only call ``exists`` on it (tool mocks, restoring a
    published snapshot) are unaffected, since that check is tenant-only.
    """
    return SqlMCPServerRepository(
        db, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


MCPServerRepositoryDep = Annotated[
    MCPServerRepository, Depends(get_mcp_server_repository)
]


def get_mcp_tool_mock_repository(
    db: DBSessionDep,
    servers: MCPServerRepositoryDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> MCPToolMockRepository:
    """Create an MCPToolMockRepository backed by the current database session.

    Restricted to the mocks the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`.
    """
    return SqlMcpToolMockRepository(
        db, servers, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


MCPToolMockRepositoryDep = Annotated[
    MCPToolMockRepository, Depends(get_mcp_tool_mock_repository)
]


def get_knowledge_base_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep, access_tag_ids: AccessTagIdsDep
) -> KnowledgeBaseRepository:
    """Create a KnowledgeBaseRepository backed by the current database session.

    Restricted to the knowledge bases the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`. Their sources and pages are
    reached only through a knowledge base fetched from it.
    """
    return SqlKnowledgeBaseRepository(
        db, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


KnowledgeBaseRepositoryDep = Annotated[
    KnowledgeBaseRepository, Depends(get_knowledge_base_repository)
]


def get_knowledge_source_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> SqlKnowledgeSourceRepository:
    """Create a SqlKnowledgeSourceRepository backed by the current database session."""
    return SqlKnowledgeSourceRepository(db, tenant_id=tenant_id)


KnowledgeSourceRepositoryDep = Annotated[
    SqlKnowledgeSourceRepository, Depends(get_knowledge_source_repository)
]


def get_knowledge_page_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> SqlKnowledgePageRepository:
    """Create a SqlKnowledgePageRepository backed by the current database session."""
    return SqlKnowledgePageRepository(db, tenant_id=tenant_id)


KnowledgePageRepositoryDep = Annotated[
    SqlKnowledgePageRepository, Depends(get_knowledge_page_repository)
]


def get_impersonation_event_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> ImpersonationEventRepository:
    """Create an ImpersonationEventRepository for the audit read routes.

    The write half of this repository (used by the impersonation flow in
    ``dependencies/auth.py``) is constructed with the session alone: the table
    has no ``tenant_id``, and scoping applies only to the reads, which narrow by
    the impersonated user's tenant. See :mod:`repositories.impersonation_event`.
    """
    return SqlImpersonationEventRepository(db, tenant_id=tenant_id)


ImpersonationEventRepositoryDep = Annotated[
    ImpersonationEventRepository, Depends(get_impersonation_event_repository)
]


def get_mcp_tool_invocation_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> McpToolInvocationRepository:
    """Create an McpToolInvocationRepository backed by the current database session."""
    return SqlMcpToolInvocationRepository(db, tenant_id=tenant_id)


McpToolInvocationRepositoryDep = Annotated[
    McpToolInvocationRepository, Depends(get_mcp_tool_invocation_repository)
]


def get_metrics_repository(
    db: DBSessionDep, tenant_id: CurrentTenantIdDep, access_tag_ids: AccessTagIdsDep
) -> MetricsRepository:
    """Create a MetricsRepository backed by the current database session.

    Metrics are computed for one tenant at a time, so this is the one
    repository factory that stays on the strict dependency even for ``GET``.
    Runs an access-control tag hides from the caller are left out of every
    metric, as they are from the run endpoints themselves.
    """
    return SqlMetricsRepository(db, tenant_id=tenant_id, access_tag_ids=access_tag_ids)


MetricsRepositoryDep = Annotated[MetricsRepository, Depends(get_metrics_repository)]


def get_notification_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> NotificationRepository:
    """Create a NotificationRepository backed by the current database session."""
    return SqlNotificationRepository(db, tenant_id=tenant_id)


NotificationRepositoryDep = Annotated[
    NotificationRepository, Depends(get_notification_repository)
]


def get_personal_access_token_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> PersonalAccessTokenRepository:
    """Create a PersonalAccessTokenRepository backed by the current database session."""
    return SqlPersonalAccessTokenRepository(db, tenant_id=tenant_id)


PersonalAccessTokenRepositoryDep = Annotated[
    PersonalAccessTokenRepository, Depends(get_personal_access_token_repository)
]


def get_outbound_email_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> OutboundEmailRepository:
    """Create an OutboundEmailRepository backed by the current database session."""
    return SqlOutboundEmailRepository(db, tenant_id=tenant_id)


OutboundEmailRepositoryDep = Annotated[
    OutboundEmailRepository, Depends(get_outbound_email_repository)
]


def get_mcp_tool_certificate_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> McpToolCertificateRepository:
    """Create an McpToolCertificateRepository backed by the current session."""
    return SqlMcpToolCertificateRepository(db, tenant_id=tenant_id)


McpToolCertificateRepositoryDep = Annotated[
    McpToolCertificateRepository, Depends(get_mcp_tool_certificate_repository)
]


def get_mcp_certificate_authority_repository(
    db: DBSessionDep,
) -> McpCertificateAuthorityRepository:
    """Create an McpCertificateAuthorityRepository backed by the current session.

    Not tenant-scoped: one root CA signs for the whole platform (see
    :mod:`models.mcp_ca` for why a per-tenant root would add key material
    without adding a boundary).
    """
    return SqlMcpCertificateAuthorityRepository(db)


McpCertificateAuthorityRepositoryDep = Annotated[
    McpCertificateAuthorityRepository, Depends(get_mcp_certificate_authority_repository)
]


def get_secret_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep, access_tag_ids: AccessTagIdsDep
) -> SecretRepository:
    """Create a SecretRepository backed by the current database session.

    Restricted to the secrets the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`. ``get_by_name``, which the
    request-scoped :class:`~infrastructure.secret_resolver.SecretResolver`
    uses to expand ``${secret:...}`` placeholders, stays tenant-only; a
    reference the caller writes is checked with ``get_visible_by_name``
    instead.
    """
    return SqlSecretRepository(db, tenant_id=tenant_id, access_tag_ids=access_tag_ids)


SecretRepositoryDep = Annotated[SecretRepository, Depends(get_secret_repository)]


def get_system_settings_repository(db: DBSessionDep) -> SystemSettingsRepository:
    """Create a SystemSettingsRepository backed by the current database session.

    Not tenant-scoped: the settings apply to the whole platform, and only a
    ``super_admin`` — who carries no ``tenant_id`` — may reach them (see
    "Tenant Isolation" in ``.claude/rules/backend-patterns.md``). Pulling in
    ``CurrentTenantIdDep`` here would make every route 403 for exactly the
    callers they exist for.
    """
    return SqlSystemSettingsRepository(db)


SystemSettingsRepositoryDep = Annotated[
    SystemSettingsRepository, Depends(get_system_settings_repository)
]


def get_tag_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> TagRepository:
    """Create a TagRepository backed by the current database session."""
    return SqlTagRepository(db, tenant_id=tenant_id)


TagRepositoryDep = Annotated[TagRepository, Depends(get_tag_repository)]


def get_data_schema_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> DataSchemaRepository:
    """Create a DataSchemaRepository backed by the current database session."""
    return SqlDataSchemaRepository(db, tenant_id=tenant_id)


DataSchemaRepositoryDep = Annotated[
    DataSchemaRepository, Depends(get_data_schema_repository)
]


def get_data_record_repository(
    db: DBSessionDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> DataRecordRepository:
    """Create a DataRecordRepository backed by the current database session.

    Restricted, like the execution repository, to the runs the caller's
    access-control tags admit.
    """
    return SqlDataRecordRepository(
        db, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


DataRecordRepositoryDep = Annotated[
    DataRecordRepository, Depends(get_data_record_repository)
]


def get_tenant_repository(db: DBSessionDep) -> TenantRepository:
    """Create a TenantRepository backed by the current database session.

    Not tenant-scoped: ``Tenant`` is the tenant root itself (see
    "Tenant Isolation" in ``.claude/rules/backend-patterns.md``).
    """
    return SqlTenantRepository(db)


TenantRepositoryDep = Annotated[TenantRepository, Depends(get_tenant_repository)]


def get_user_repository(db: DBSessionDep) -> UserRepository:
    """Create a UserRepository backed by the current database session."""
    return SqlUserRepository(db)


UserRepositoryDep = Annotated[UserRepository, Depends(get_user_repository)]


def get_user_avatar_repository(db: DBSessionDep) -> UserAvatarRepository:
    """Create a UserAvatarRepository backed by the current database session."""
    return SqlUserAvatarRepository(db)


UserAvatarRepositoryDep = Annotated[
    UserAvatarRepository, Depends(get_user_avatar_repository)
]


def get_user_group_repository(
    db: DBSessionDep, users: UserRepositoryDep, tenant_id: CurrentTenantScopeDep
) -> UserGroupRepository:
    """Create a UserGroupRepository backed by the current database session."""
    return SqlUserGroupRepository(db, users, tenant_id=tenant_id)


UserGroupRepositoryDep = Annotated[
    UserGroupRepository, Depends(get_user_group_repository)
]


def get_effective_role_repository(db: DBSessionDep) -> EffectiveRoleRepository:
    """Create an EffectiveRoleRepository backed by the current database session.

    Takes no ``tenant_id``: resolving a user's inherited roles has to work for
    a platform-scoped caller who has selected no tenant, and memberships are
    already tenant-validated when they are written — see
    :mod:`repositories.effective_roles`.
    """
    return SqlEffectiveRoleRepository(db)


EffectiveRoleRepositoryDep = Annotated[
    EffectiveRoleRepository, Depends(get_effective_role_repository)
]


def get_workflow_repository(
    db: DBSessionDep,
    skills: AgentSkillRepositoryDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> WorkflowRepository:
    """Create a WorkflowRepository backed by the current database session.

    Restricted to the workflows the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`.
    """
    return SqlWorkflowRepository(
        db, skills, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


WorkflowRepositoryDep = Annotated[WorkflowRepository, Depends(get_workflow_repository)]


def get_workflow_published_version_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> WorkflowPublishedVersionRepository:
    """Create a WorkflowPublishedVersionRepository backed by the current database session."""
    return SqlWorkflowPublishedVersionRepository(db, tenant_id=tenant_id)


WorkflowPublishedVersionRepositoryDep = Annotated[
    WorkflowPublishedVersionRepository,
    Depends(get_workflow_published_version_repository),
]


def get_workflow_execution_repository(
    db: DBSessionDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> WorkflowExecutionRepository:
    """Create a WorkflowExecutionRepository backed by the current database session.

    Restricted to the runs the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`. A run copies its workflow's
    access-control tags when it starts (see :mod:`models.tag`), and this is the
    one factory every execution-scoped service composes, so a caller whose
    groups have since lost such a tag gets a 404 from driving the run's agent,
    reading its tasks, or deciding its approvals alike -- before the
    participant-based
    :class:`services.workflow_execution_access.WorkflowExecutionAccessPolicy`
    ever runs.
    """
    return SqlWorkflowExecutionRepository(
        db, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


WorkflowExecutionRepositoryDep = Annotated[
    WorkflowExecutionRepository, Depends(get_workflow_execution_repository)
]


def get_session_file_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> SessionFileRepository:
    """Create a SessionFileRepository backed by the current database session."""
    return SqlSessionFileRepository(db, tenant_id=tenant_id)


SessionFileRepositoryDep = Annotated[
    SessionFileRepository, Depends(get_session_file_repository)
]


def get_mcp_elicitation_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> MCPElicitationRepository:
    """Create an MCPElicitationRepository backed by the current database session."""
    return SqlMCPElicitationRepository(db, tenant_id=tenant_id)


MCPElicitationRepositoryDep = Annotated[
    MCPElicitationRepository, Depends(get_mcp_elicitation_repository)
]


def get_input_request_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> InputRequestRepository:
    """Create an InputRequestRepository backed by the current database session."""
    return SqlInputRequestRepository(db, tenant_id=tenant_id)


InputRequestRepositoryDep = Annotated[
    InputRequestRepository, Depends(get_input_request_repository)
]


def get_message_meta_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> MessageMetaRepository:
    """Create a MessageMetaRepository backed by the current database session."""
    return SqlMessageMetaRepository(db, tenant_id=tenant_id)


MessageMetaRepositoryDep = Annotated[
    MessageMetaRepository, Depends(get_message_meta_repository)
]


def get_workflow_task_repository(
    db: DBSessionDep,
    execution_repo: WorkflowExecutionRepositoryDep,
    mcp_repo: MCPServerRepositoryDep,
    tenant_id: CurrentTenantScopeDep,
) -> WorkflowTaskRepository:
    """Create a WorkflowTaskRepository backed by the current database session.

    The injected WorkflowExecutionRepository is used to validate that the parent
    session exists when creating tasks; the MCPServerRepository validates the
    servers referenced by tool bindings.
    """
    return SqlWorkflowTaskRepository(db, execution_repo, mcp_repo, tenant_id=tenant_id)


WorkflowTaskRepositoryDep = Annotated[
    WorkflowTaskRepository, Depends(get_workflow_task_repository)
]


def get_execution_session_repository(
    db: DBSessionDep, tenant_id: CurrentTenantScopeDep
) -> ExecutionSessionRepository:
    """Create an ExecutionSessionRepository backed by the current database session."""
    return SqlExecutionSessionRepository(db, tenant_id=tenant_id)


ExecutionSessionRepositoryDep = Annotated[
    ExecutionSessionRepository, Depends(get_execution_session_repository)
]


def get_workflow_task_template_repository(
    db: DBSessionDep,
    workflows: WorkflowRepositoryDep,
    mcp_repo: MCPServerRepositoryDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> WorkflowTaskTemplateRepository:
    """Create a WorkflowTaskTemplateRepository backed by the current database session.

    The injected WorkflowRepository is used to validate that the parent
    workflow exists when creating templates; the MCPServerRepository validates
    the servers referenced by tool bindings. Restricted, like the workflow
    repository, to templates of workflows the caller may act on -- see
    :func:`dependencies.auth.get_access_tag_ids`.
    """
    return SqlWorkflowTaskTemplateRepository(
        db, workflows, mcp_repo, tenant_id=tenant_id, access_tag_ids=access_tag_ids
    )


WorkflowTaskTemplateRepositoryDep = Annotated[
    WorkflowTaskTemplateRepository, Depends(get_workflow_task_template_repository)
]


def get_approval_repository(
    db: DBSessionDep,
    execution_repo: WorkflowExecutionRepositoryDep,
    group_repo: UserGroupRepositoryDep,
    tenant_id: CurrentTenantScopeDep,
    access_tag_ids: AccessTagIdsDep,
) -> ApprovalRepository:
    """Create an ApprovalRepository backed by the current database session.

    The injected WorkflowExecutionRepository is used to validate that the parent
    session exists when creating an approval, and the UserGroupRepository that a
    group destination exists. Both arrive from the same request-cached factories
    as this one, so all three share the acting ``tenant_id``.

    Restricted to the approvals whose WorkflowExecution the caller may act on
    -- see :func:`get_workflow_execution_repository`: an approval carries no
    tags of its own and is gated by its execution's, so deciding one (``PATCH
    /approvals/{id}``) 404s for a caller who has lost the tag just as browsing
    it does.
    """
    return SqlApprovalRepository(
        db,
        execution_repo,
        group_repo,
        tenant_id=tenant_id,
        access_tag_ids=access_tag_ids,
    )


ApprovalRepositoryDep = Annotated[ApprovalRepository, Depends(get_approval_repository)]
