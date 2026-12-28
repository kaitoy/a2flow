"""Per-request service (use case) dependencies wiring repositories and singletons.

Each service is constructed from the request-scoped repositories it operates on,
plus any singletons it needs (the skill manager, the agent registry). These are
the dependencies routers inject to invoke business logic.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends

from config import get_settings
from infrastructure.llm_settings import LlmSettingsResolver
from infrastructure.secret_resolver import SecretResolver, tenant_secret_resolver
from infrastructure.tenant_cipher import TenantCiphers
from infrastructure.vault_client import TenantVaults
from repositories.saml_used_request import SqlSamlUsedRequestRepository
from repositories.secret import SqlSecretRepository
from repositories.session_file import SessionFileRepository
from repositories.session_stream import SessionStreamRepository
from repositories.user_group import SqlUserGroupRepository
from services.agent_skill import AgentSkillService
from services.agent_skill_sync import sync_agent_skill
from services.approval import ApprovalService
from services.approver_groups import ApproverGroupResolver
from services.data_record import DataCollector, DataRecordService
from services.data_schema import DataSchemaService
from services.email_verification import EmailVerificationService
from services.impersonation_event import ImpersonationEventService
from services.knowledge_base import KnowledgeBaseService
from services.knowledge_ingest import run_knowledge_job
from services.mcp_elicitation import MCPElicitationService
from services.mcp_registry import MCPRegistryService
from services.mcp_server import MCPServerService
from services.mcp_tool_certificate import McpToolCertificateService
from services.mcp_tool_invocation import McpToolInvocationService
from services.mcp_tool_mock import MCPToolMockService
from services.metrics import MetricsService
from services.notification import NotificationService
from services.notification_dispatch import NotificationDispatcher
from services.oidc_login import OidcLoginService
from services.outbound_email import OutboundEmailService
from services.personal_access_token import PersonalAccessTokenService
from services.saml_login import SamlLoginService
from services.secret import SecretService
from services.session_file import SessionFileService, SessionFileStore
from services.signup import SignupService
from services.sso_login import SsoLoginService
from services.system_settings import SystemSettingsService
from services.tag import TagService
from services.tenant import TenantService
from services.user import UserService
from services.user_avatar import UserAvatarService
from services.user_group import UserGroupService
from services.workflow import WorkflowService
from services.workflow_design import WorkflowDesignService, start_workflow_generation
from services.workflow_execution import WorkflowExecutionService
from services.workflow_execution_access import WorkflowExecutionAccessPolicy
from services.workflow_task import WorkflowTaskService
from services.workflow_task_template import WorkflowTaskTemplateService

from .auth import AuthServiceDep, CurrentTenantScopeDep
from .context import APP_NAME
from .repository import (
    AgentSkillLookupDep,
    AgentSkillRepositoryDep,
    ApprovalRepositoryDep,
    AuthSessionRepositoryDep,
    DataRecordRepositoryDep,
    DataSchemaRepositoryDep,
    DBSessionDep,
    EffectiveRoleRepositoryDep,
    ExecutionSessionRepositoryDep,
    ImpersonationEventRepositoryDep,
    InputRequestRepositoryDep,
    KnowledgeBaseRepositoryDep,
    KnowledgePageRepositoryDep,
    KnowledgeSourceRepositoryDep,
    McpCertificateAuthorityRepositoryDep,
    MCPElicitationRepositoryDep,
    MCPServerRepositoryDep,
    McpToolCertificateRepositoryDep,
    McpToolInvocationRepositoryDep,
    MCPToolMockRepositoryDep,
    MessageMetaRepositoryDep,
    MetricsRepositoryDep,
    NotificationRepositoryDep,
    OutboundEmailRepositoryDep,
    PersonalAccessTokenRepositoryDep,
    SecretRepositoryDep,
    SessionFileRepositoryDep,
    SystemSettingsRepositoryDep,
    TagRepositoryDep,
    TenantRepositoryDep,
    UserAvatarRepositoryDep,
    UserGroupRepositoryDep,
    UserRepositoryDep,
    WorkflowExecutionRepositoryDep,
    WorkflowPublishedVersionRepositoryDep,
    WorkflowRepositoryDep,
    WorkflowTaskRepositoryDep,
    WorkflowTaskTemplateRepositoryDep,
)
from .singletons import (
    AgentRegistryDep,
    CaptchaVerifierDep,
    EmailSenderDep,
    OidcClientDep,
    SecretCipherDep,
    SessionServiceDep,
    SkillManagerDep,
)


def get_agent_skill_service(
    repo: AgentSkillRepositoryDep,
    secrets: SecretRepositoryDep,
    skill_manager: SkillManagerDep,
) -> AgentSkillService:
    """Create an AgentSkillService backed by the request's repositories."""
    return AgentSkillService(repo, secrets, skill_manager)


AgentSkillServiceDep = Annotated[AgentSkillService, Depends(get_agent_skill_service)]

#: The background clone/pull job, as the agent-skills router hands it to
#: ``BackgroundTasks``.
SkillSyncJob = Callable[..., Awaitable[None]]


def get_skill_sync_job() -> SkillSyncJob:
    """Return the background job that clones a skill's repository into the store.

    Injected rather than called by name so tests can override it: the real job
    opens a database session of its own on the application engine, which a test
    driving the router over an in-memory database has no way to redirect.
    """
    return sync_agent_skill


SkillSyncJobDep = Annotated[SkillSyncJob, Depends(get_skill_sync_job)]


def get_tenant_vaults(db: DBSessionDep) -> TenantVaults:
    """Create the per-request source of the Vault client each tenant reads with."""
    return TenantVaults(db)


TenantVaultsDep = Annotated[TenantVaults, Depends(get_tenant_vaults)]


def get_llm_settings_resolver(
    db: DBSessionDep, cipher: SecretCipherDep
) -> LlmSettingsResolver:
    """Create the per-request source of the LLM each tenant's agents run on."""
    return LlmSettingsResolver(db, cipher)


LlmSettingsResolverDep = Annotated[
    LlmSettingsResolver, Depends(get_llm_settings_resolver)
]


def get_tenant_ciphers(db: DBSessionDep) -> TenantCiphers:
    """Create the per-request source of each tenant's data-key cipher."""
    return TenantCiphers(db)


TenantCiphersDep = Annotated[TenantCiphers, Depends(get_tenant_ciphers)]


def get_secret_resolver(
    repo: SecretRepositoryDep,
    ciphers: TenantCiphersDep,
    vaults: TenantVaultsDep,
) -> SecretResolver:
    """Create a SecretResolver wiring the repository, tenant ciphers and Vaults."""
    return SecretResolver(repo, ciphers, vaults)


SecretResolverDep = Annotated[SecretResolver, Depends(get_secret_resolver)]


def get_secret_service(
    repo: SecretRepositoryDep,
    ciphers: TenantCiphersDep,
    resolver: SecretResolverDep,
    tenant_id: CurrentTenantScopeDep,
) -> SecretService:
    """Create a SecretService wiring the repository, tenant ciphers, and resolver.

    Declared after :func:`get_secret_resolver` because it annotates against
    ``SecretResolverDep``. FastAPI caches ``Depends()`` per request, so the
    resolver's repository is the very same tenant-scoped instance the service
    holds.
    """
    return SecretService(repo, ciphers, resolver, tenant_id=tenant_id)


SecretServiceDep = Annotated[SecretService, Depends(get_secret_service)]


def get_tag_service(repo: TagRepositoryDep) -> TagService:
    """Create a TagService backed by the request's tenant-scoped repository."""
    return TagService(repo)


TagServiceDep = Annotated[TagService, Depends(get_tag_service)]


def get_data_schema_service(repo: DataSchemaRepositoryDep) -> DataSchemaService:
    """Create a DataSchemaService backed by the request's tenant-scoped repository."""
    return DataSchemaService(repo)


DataSchemaServiceDep = Annotated[DataSchemaService, Depends(get_data_schema_service)]


def get_mcp_server_service(
    db: DBSessionDep,
    repo: MCPServerRepositoryDep,
    resolver: SecretResolverDep,
    tenant_id: CurrentTenantScopeDep,
) -> MCPServerService:
    """Create an MCPServerService backed by the request's repository and resolver.

    The tenant is the one the repository is scoped to (cached per request); the
    service launches an unsaved script under test in that tenant's sandbox. A
    registered server's secrets resolve in that server's own tenant instead,
    through ``secrets_for_tenant``.
    """
    return MCPServerService(
        repo,
        resolver,
        tenant_id,
        secrets_for_tenant=lambda server_tenant: tenant_secret_resolver(
            db, server_tenant
        ),
    )


MCPServerServiceDep = Annotated[MCPServerService, Depends(get_mcp_server_service)]


def get_mcp_tool_mock_service(repo: MCPToolMockRepositoryDep) -> MCPToolMockService:
    """Create an MCPToolMockService backed by the request's repository."""
    return MCPToolMockService(repo)


MCPToolMockServiceDep = Annotated[
    MCPToolMockService, Depends(get_mcp_tool_mock_service)
]


def get_mcp_tool_invocation_service(
    repo: McpToolInvocationRepositoryDep,
) -> McpToolInvocationService:
    """Create an McpToolInvocationService for the tenant-wide audit read routes.

    Built on the read repository because the service exposes nothing but reads,
    which a platform-scoped caller may run across every tenant at once.
    """
    return McpToolInvocationService(repo)


McpToolInvocationServiceDep = Annotated[
    McpToolInvocationService, Depends(get_mcp_tool_invocation_service)
]


def get_impersonation_event_service(
    repo: ImpersonationEventRepositoryDep,
) -> ImpersonationEventService:
    """Create an ImpersonationEventService for the audit read routes."""
    return ImpersonationEventService(repo)


ImpersonationEventServiceDep = Annotated[
    ImpersonationEventService, Depends(get_impersonation_event_service)
]


def get_mcp_registry_service() -> MCPRegistryService:
    """Create an MCPRegistryService for official-registry discovery."""
    return MCPRegistryService()


MCPRegistryServiceDep = Annotated[MCPRegistryService, Depends(get_mcp_registry_service)]


def get_metrics_service(
    repo: MetricsRepositoryDep, emails: OutboundEmailRepositoryDep
) -> MetricsService:
    """Create a MetricsService, resolving the day-boundary timezone from settings."""
    return MetricsService(repo, emails, timezone=get_settings().timezone)


MetricsServiceDep = Annotated[MetricsService, Depends(get_metrics_service)]


def get_notification_service(repo: NotificationRepositoryDep) -> NotificationService:
    """Create a NotificationService backed by the request's repository."""
    return NotificationService(repo)


NotificationServiceDep = Annotated[
    NotificationService, Depends(get_notification_service)
]


def get_personal_access_token_service(
    repo: PersonalAccessTokenRepositoryDep,
    users: UserRepositoryDep,
    tenants: TenantRepositoryDep,
    roles: EffectiveRoleRepositoryDep,
) -> PersonalAccessTokenService:
    """Create a PersonalAccessTokenService backed by the request's repositories."""
    return PersonalAccessTokenService(repo, users, tenants, roles)


PersonalAccessTokenServiceDep = Annotated[
    PersonalAccessTokenService, Depends(get_personal_access_token_service)
]


def get_system_settings_service(
    repo: SystemSettingsRepositoryDep, cipher: SecretCipherDep
) -> SystemSettingsService:
    """Create a SystemSettingsService backed by the request's repository."""
    return SystemSettingsService(repo, cipher)


SystemSettingsServiceDep = Annotated[
    SystemSettingsService, Depends(get_system_settings_service)
]


def get_signup_service(
    db: DBSessionDep,
    auth: AuthServiceDep,
    system_settings: SystemSettingsServiceDep,
    sender: EmailSenderDep,
    captcha_verifier: CaptchaVerifierDep,
) -> SignupService:
    """Create a SignupService writing through the request's database session."""
    return SignupService(db, auth, system_settings, sender, captcha_verifier)


SignupServiceDep = Annotated[SignupService, Depends(get_signup_service)]


def get_email_verification_service(
    db: DBSessionDep,
    users: UserRepositoryDep,
    system_settings: SystemSettingsServiceDep,
) -> EmailVerificationService:
    """Create an EmailVerificationService queuing through the request's session.

    Takes no tenant-scoped repository, for the reason :func:`get_user_service`
    gives.
    """
    return EmailVerificationService(db, users, system_settings)


EmailVerificationServiceDep = Annotated[
    EmailVerificationService, Depends(get_email_verification_service)
]


def get_notification_dispatcher(
    db: DBSessionDep,
    notifications: NotificationRepositoryDep,
    users: UserRepositoryDep,
    settings: SystemSettingsServiceDep,
    emails: OutboundEmailRepositoryDep,
) -> NotificationDispatcher:
    """Create a NotificationDispatcher backed by the request's collaborators.

    Takes the session as well as the repositories: the dispatcher writes the
    notification and its queued email in one transaction, so it owns the commit
    (see :mod:`services.notification_dispatch`). FastAPI caches ``Depends``
    results per request, so this is the same session the repositories hold.

    Request-scoped counterpart of
    :func:`services.notification_dispatch.build_notification_dispatcher`, which
    the agent tools and background jobs use because they run outside request
    scope.
    """
    return NotificationDispatcher(db, notifications, users, settings, emails)


NotificationDispatcherDep = Annotated[
    NotificationDispatcher, Depends(get_notification_dispatcher)
]


def get_outbound_email_service(
    repo: OutboundEmailRepositoryDep,
) -> OutboundEmailService:
    """Create an OutboundEmailService backed by the request's tenant-scoped repository."""
    return OutboundEmailService(repo)


OutboundEmailServiceDep = Annotated[
    OutboundEmailService, Depends(get_outbound_email_service)
]


def get_tenant_service(
    db: DBSessionDep,
    repo: TenantRepositoryDep,
    users: UserRepositoryDep,
) -> TenantService:
    """Create a TenantService backed by the request's repositories.

    The secret repository is built per tenant rather than injected: tenant
    routes address a tenant by id, not by the caller's acting tenant, and only
    an ``admin`` or ``super_admin`` reaches a write that names a secret, so no
    access-tag restriction applies.
    """
    return TenantService(
        repo,
        users,
        secrets_for_tenant=lambda tenant_id: SqlSecretRepository(
            db, tenant_id=tenant_id
        ),
    )


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]


def get_user_service(
    repo: UserRepositoryDep,
    effective_roles: EffectiveRoleRepositoryDep,
    sessions: AuthSessionRepositoryDep,
    verification: EmailVerificationServiceDep,
) -> UserService:
    """Create a UserService backed by the request's repositories.

    Deliberately takes no tenant-scoped repository: ``CurrentTenantIdDep``
    raises for a platform-scoped caller who has selected no tenant, which
    would lock a tenant-less super admin out of every user route -- including
    their own profile page. ``EffectiveRoleRepositoryDep`` is tenant-unscoped
    and therefore safe to pull in here.
    """
    return UserService(repo, effective_roles, sessions, verification)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_user_group_service(repo: UserGroupRepositoryDep) -> UserGroupService:
    """Create a UserGroupService backed by the request's repository."""
    return UserGroupService(repo)


UserGroupServiceDep = Annotated[UserGroupService, Depends(get_user_group_service)]


def get_oidc_login_service(
    db: DBSessionDep,
    tenants: TenantRepositoryDep,
    users: UserRepositoryDep,
    auth: AuthServiceDep,
    oidc: OidcClientDep,
    cipher: SecretCipherDep,
) -> OidcLoginService:
    """Create an OidcLoginService for the unauthenticated SSO redirects.

    Nothing here depends on the caller's session: the tenant comes from the
    request (``start``) or the state cookie (``complete``), so the user-group
    repository is built per tenant, with no access-tag restriction.
    """
    return OidcLoginService(
        tenants=tenants,
        users=users,
        auth=auth,
        oidc=oidc,
        cipher=cipher,
        groups_for_tenant=lambda tenant_id: SqlUserGroupRepository(
            db, users, tenant_id=tenant_id
        ),
        secrets_for_tenant=lambda tenant_id: tenant_secret_resolver(db, tenant_id),
    )


OidcLoginServiceDep = Annotated[OidcLoginService, Depends(get_oidc_login_service)]


def get_saml_login_service(
    db: DBSessionDep,
    tenants: TenantRepositoryDep,
    users: UserRepositoryDep,
    auth: AuthServiceDep,
    cipher: SecretCipherDep,
) -> SamlLoginService:
    """Create a SamlLoginService for the unauthenticated SSO redirects.

    Built like :func:`get_oidc_login_service`, for the same reason.
    """
    return SamlLoginService(
        tenants=tenants,
        users=users,
        auth=auth,
        cipher=cipher,
        groups_for_tenant=lambda tenant_id: SqlUserGroupRepository(
            db, users, tenant_id=tenant_id
        ),
        used_requests=SqlSamlUsedRequestRepository(db),
    )


SamlLoginServiceDep = Annotated[SamlLoginService, Depends(get_saml_login_service)]


def get_sso_login_service(
    tenants: TenantRepositoryDep,
    oidc: OidcLoginServiceDep,
    saml: SamlLoginServiceDep,
) -> SsoLoginService:
    """Create the SsoLoginService that starts a sign-in over the tenant's protocol."""
    return SsoLoginService(tenants=tenants, oidc=oidc, saml=saml)


SsoLoginServiceDep = Annotated[SsoLoginService, Depends(get_sso_login_service)]


def get_user_avatar_service(repo: UserAvatarRepositoryDep) -> UserAvatarService:
    """Create a UserAvatarService backed by the request's repository."""
    return UserAvatarService(repo)


UserAvatarServiceDep = Annotated[UserAvatarService, Depends(get_user_avatar_service)]


def get_workflow_service(
    workflows: WorkflowRepositoryDep,
    skills: AgentSkillLookupDep,
    execution_repo: WorkflowExecutionRepositoryDep,
    templates: WorkflowTaskTemplateRepositoryDep,
    tasks: WorkflowTaskRepositoryDep,
    sessions: ExecutionSessionRepositoryDep,
    versions: WorkflowPublishedVersionRepositoryDep,
    meta: MessageMetaRepositoryDep,
    mocks: MCPToolMockRepositoryDep,
    llms: LlmSettingsResolverDep,
    session_service: SessionServiceDep,
    db: DBSessionDep,
) -> WorkflowService:
    """Create a WorkflowService wiring its repositories, LLM resolver, and session store.

    The design session is served by the session store, which holds its chat
    history, the metadata repository, which records which developer sent each
    message in that shared chat, and the stream repository, which tells a
    viewer where to pick up a turn under way. Its turns themselves are run by
    the session runner, not here.
    """
    return WorkflowService(
        workflows,
        skills,
        execution_repo,
        templates,
        tasks,
        sessions,
        versions,
        meta,
        mocks,
        SessionStreamRepository(db),
        llms,
        session_service,
        APP_NAME,
    )


WorkflowServiceDep = Annotated[WorkflowService, Depends(get_workflow_service)]


def get_workflow_design_service(
    workflows: WorkflowRepositoryDep,
    skills: AgentSkillRepositoryDep,
    templates: WorkflowTaskTemplateRepositoryDep,
    versions: WorkflowPublishedVersionRepositoryDep,
    knowledge_bases: KnowledgeBaseRepositoryDep,
    llms: LlmSettingsResolverDep,
    session_service: SessionServiceDep,
) -> WorkflowDesignService:
    """Create a WorkflowDesignService wiring the repositories, LLM resolver and the session store."""
    return WorkflowDesignService(
        workflows,
        skills,
        templates,
        versions,
        knowledge_bases,
        llms,
        session_service,
        APP_NAME,
    )


WorkflowDesignServiceDep = Annotated[
    WorkflowDesignService, Depends(get_workflow_design_service)
]

#: Starts a generated workflow's design run, as the agent-skills router calls it.
WorkflowGenerationJob = Callable[..., Awaitable[None]]


def get_workflow_generation_job(
    sessions: ExecutionSessionRepositoryDep,
    session_service: SessionServiceDep,
) -> WorkflowGenerationJob:
    """Return what starts the design run of a newly generated workflow.

    It queues the prompt on the workflow's design session for the session
    runner (:func:`services.workflow_design.start_workflow_generation`).
    Injected rather than called by name so tests can override it: the real
    run is a full agent turn against an LLM.
    """

    async def job(
        workflow_id: str, prompt: str, *, session_id: str, user_id: str
    ) -> None:
        await start_workflow_generation(
            sessions,
            workflow_id,
            prompt,
            session_id=session_id,
            user_id=user_id,
            session_service=session_service,
            app_name=APP_NAME,
        )

    return job


WorkflowGenerationJobDep = Annotated[
    WorkflowGenerationJob, Depends(get_workflow_generation_job)
]


def get_approver_group_resolver(
    groups: UserGroupRepositoryDep,
    effective_roles: EffectiveRoleRepositoryDep,
) -> ApproverGroupResolver:
    """Create the resolver for the groups a caller may approve for."""
    return ApproverGroupResolver(groups, effective_roles)


ApproverGroupResolverDep = Annotated[
    ApproverGroupResolver, Depends(get_approver_group_resolver)
]


def get_workflow_execution_access_policy(
    approvals: ApprovalRepositoryDep,
    approver_groups: ApproverGroupResolverDep,
    input_requests: InputRequestRepositoryDep,
) -> WorkflowExecutionAccessPolicy:
    """Create the access policy for workflow-execution-scoped operations."""
    return WorkflowExecutionAccessPolicy(approvals, approver_groups, input_requests)


WorkflowExecutionAccessPolicyDep = Annotated[
    WorkflowExecutionAccessPolicy, Depends(get_workflow_execution_access_policy)
]


def _session_file_store(files: SessionFileRepository) -> SessionFileStore:
    """Build the validating session-file store both service factories wrap.

    The size limits come from settings rather than from a route, so the two
    scopes cannot drift into enforcing different caps.
    """
    settings = get_settings()
    return SessionFileStore(
        files,
        max_file_bytes=settings.session_file_max_bytes,
        max_total_bytes=settings.session_files_max_total_bytes,
    )


def get_session_file_service(
    files: SessionFileRepositoryDep,
    executions: WorkflowExecutionRepositoryDep,
    access: WorkflowExecutionAccessPolicyDep,
) -> SessionFileService:
    """Create a SessionFileService for a route that acts on a run's files."""
    return SessionFileService(_session_file_store(files), executions, access)


SessionFileServiceDep = Annotated[SessionFileService, Depends(get_session_file_service)]


def get_knowledge_base_service(
    repo: KnowledgeBaseRepositoryDep,
    sources: KnowledgeSourceRepositoryDep,
    pages: KnowledgePageRepositoryDep,
    workflows: WorkflowRepositoryDep,
    llms: LlmSettingsResolverDep,
) -> KnowledgeBaseService:
    """Create a KnowledgeBaseService backed by the request's repositories."""
    return KnowledgeBaseService(
        repo,
        sources,
        pages,
        workflows,
        llms,
        max_source_bytes=get_settings().knowledge_source_max_bytes,
    )


KnowledgeBaseServiceDep = Annotated[
    KnowledgeBaseService, Depends(get_knowledge_base_service)
]

#: The background ingest/removal job, as the knowledge-bases router hands it to
#: ``BackgroundTasks``.
KnowledgeJob = Callable[..., Awaitable[None]]


def get_knowledge_job() -> KnowledgeJob:
    """Return the background job that folds a source into its wiki or takes it out.

    Injected rather than called by name so tests can override it: the real job
    opens a database session of its own and calls the configured LLM.
    """
    return run_knowledge_job


KnowledgeJobDep = Annotated[KnowledgeJob, Depends(get_knowledge_job)]


def get_mcp_elicitation_service(
    elicitations: MCPElicitationRepositoryDep,
    executions: WorkflowExecutionRepositoryDep,
    access: WorkflowExecutionAccessPolicyDep,
) -> MCPElicitationService:
    """Create an MCPElicitationService for a route that reads or answers a question."""
    return MCPElicitationService(elicitations, executions, access)


MCPElicitationServiceDep = Annotated[
    MCPElicitationService, Depends(get_mcp_elicitation_service)
]


def get_data_record_service(
    records: DataRecordRepositoryDep,
    schemas: DataSchemaRepositoryDep,
    access: WorkflowExecutionAccessPolicyDep,
) -> DataRecordService:
    """Create a DataRecordService backed by the request's repositories."""
    return DataRecordService(records, schemas, access)


DataRecordServiceDep = Annotated[DataRecordService, Depends(get_data_record_service)]


def get_workflow_execution_service(
    execution_repo: WorkflowExecutionRepositoryDep,
    tasks: WorkflowTaskRepositoryDep,
    meta: MessageMetaRepositoryDep,
    invocations: McpToolInvocationRepositoryDep,
    skills: AgentSkillLookupDep,
    skills_store: SkillManagerDep,
    registry: AgentRegistryDep,
    llms: LlmSettingsResolverDep,
    session_service: SessionServiceDep,
    access: WorkflowExecutionAccessPolicyDep,
    input_requests: InputRequestRepositoryDep,
    sessions: ExecutionSessionRepositoryDep,
    records: DataRecordRepositoryDep,
    schemas: DataSchemaRepositoryDep,
    db: DBSessionDep,
) -> WorkflowExecutionService:
    """Create a WorkflowExecutionService wiring the repositories, skill store, agent registry, session store, and access policy.

    The skill repository is the unrestricted lookup: an execution's skill is
    resolved on behalf of a run the caller is already authorized for, not as a
    skill the caller manages -- see ``get_agent_skill_lookup``.
    """
    return WorkflowExecutionService(
        execution_repo,
        tasks,
        meta,
        invocations,
        skills,
        skills_store,
        registry,
        llms,
        session_service,
        APP_NAME,
        access,
        input_requests,
        sessions,
        SessionStreamRepository(db),
        DataCollector(records, schemas, tasks),
    )


WorkflowExecutionServiceDep = Annotated[
    WorkflowExecutionService, Depends(get_workflow_execution_service)
]


def get_mcp_tool_certificate_service(
    certificates: McpToolCertificateRepositoryDep,
    tasks: WorkflowTaskRepositoryDep,
    authorities: McpCertificateAuthorityRepositoryDep,
    ciphers: TenantCiphersDep,
    approvals: ApprovalRepositoryDep,
) -> McpToolCertificateService:
    """Create an McpToolCertificateService backed by the request's repositories."""
    return McpToolCertificateService(
        certificates, tasks, authorities, ciphers, approvals
    )


McpToolCertificateServiceDep = Annotated[
    McpToolCertificateService, Depends(get_mcp_tool_certificate_service)
]


def get_workflow_task_service(
    repo: WorkflowTaskRepositoryDep,
    execution_repo: WorkflowExecutionRepositoryDep,
    access: WorkflowExecutionAccessPolicyDep,
    approvals: ApprovalRepositoryDep,
    notifications: NotificationDispatcherDep,
    certificates: McpToolCertificateServiceDep,
    sessions: ExecutionSessionRepositoryDep,
    records: DataRecordRepositoryDep,
    schemas: DataSchemaRepositoryDep,
) -> WorkflowTaskService:
    """Create a WorkflowTaskService wiring the task, execution, ADK-session, and approval repositories, the notification dispatcher, and the access policy."""
    return WorkflowTaskService(
        repo,
        execution_repo,
        access,
        approvals,
        notifications,
        certificates,
        sessions,
        DataCollector(records, schemas, repo),
    )


WorkflowTaskServiceDep = Annotated[
    WorkflowTaskService, Depends(get_workflow_task_service)
]


def get_workflow_task_template_service(
    repo: WorkflowTaskTemplateRepositoryDep,
    workflows: WorkflowRepositoryDep,
    versions: WorkflowPublishedVersionRepositoryDep,
) -> WorkflowTaskTemplateService:
    """Create a WorkflowTaskTemplateService wiring the template and workflow repositories."""
    return WorkflowTaskTemplateService(repo, workflows, versions)


WorkflowTaskTemplateServiceDep = Annotated[
    WorkflowTaskTemplateService, Depends(get_workflow_task_template_service)
]


def get_approval_service(
    repo: ApprovalRepositoryDep,
    approver_groups: ApproverGroupResolverDep,
    certificates: McpToolCertificateServiceDep,
    executions: WorkflowExecutionRepositoryDep,
    sessions: ExecutionSessionRepositoryDep,
) -> ApprovalService:
    """Create an ApprovalService backed by the request's repositories.

    ``executions`` is read only for its tag attachments -- see
    ``ApprovalService.__init__``.
    """
    return ApprovalService(repo, approver_groups, certificates, executions, sessions)


ApprovalServiceDep = Annotated[ApprovalService, Depends(get_approval_service)]
