from fastapi import APIRouter, Depends

from dependencies.auth import (
    get_current_user,
    require_password_changed,
    verify_csrf,
)
from routers import (
    admin_settings,
    agent,
    agent_skills,
    approvals,
    auth,
    data_records,
    data_schemas,
    demo_data,
    health,
    impersonation_events,
    knowledge_bases,
    mcp_registry,
    mcp_servers,
    mcp_tool_certificates,
    mcp_tool_invocations,
    mcp_tool_mocks,
    metrics,
    notifications,
    outbound_emails,
    personal_access_tokens,
    secrets,
    sessions,
    system_settings,
    tags,
    tenant,
    user,
    user_groups,
    workflow_executions,
    workflow_task_templates,
    workflow_tasks,
    workflows,
)

api_router = APIRouter(prefix="/api/v1")

#: Dependencies applied to every protected resource router: a valid session is
#: required (``get_current_user``) and state-changing requests must pass CSRF
#: validation (``verify_csrf``), and a user made to change an admin-chosen
#: password is refused until they do (``require_password_changed``). The auth
#: and health routers are intentionally left unguarded so login and liveness
#: probes work without a session, and so the password can still be changed.
_protected = [
    Depends(get_current_user),
    Depends(verify_csrf),
    Depends(require_password_changed),
]
#: ``_protected`` without ``require_password_changed``: personal access tokens
#: may be issued even while the user must still change an admin-chosen password.
_protected_before_password_change = [
    Depends(get_current_user),
    Depends(verify_csrf),
]

# Public routers (no auth/CSRF guard).
api_router.include_router(auth.router)
api_router.include_router(health.router)

# Protected resource routers.
api_router.include_router(agent.router, dependencies=_protected)
api_router.include_router(agent_skills.router, dependencies=_protected)
api_router.include_router(mcp_tool_certificates.router, dependencies=_protected)
api_router.include_router(approvals.router, dependencies=_protected)
api_router.include_router(data_records.router, dependencies=_protected)
api_router.include_router(data_schemas.router, dependencies=_protected)
api_router.include_router(impersonation_events.router, dependencies=_protected)
api_router.include_router(knowledge_bases.router, dependencies=_protected)
api_router.include_router(mcp_registry.router, dependencies=_protected)
api_router.include_router(mcp_servers.router, dependencies=_protected)
api_router.include_router(mcp_tool_invocations.router, dependencies=_protected)
api_router.include_router(mcp_tool_mocks.router, dependencies=_protected)
api_router.include_router(metrics.router, dependencies=_protected)
api_router.include_router(notifications.router, dependencies=_protected)
api_router.include_router(outbound_emails.router, dependencies=_protected)
api_router.include_router(
    personal_access_tokens.router, dependencies=_protected_before_password_change
)
api_router.include_router(secrets.router, dependencies=_protected)
api_router.include_router(sessions.router, dependencies=_protected)
api_router.include_router(system_settings.router, dependencies=_protected)
api_router.include_router(tags.router, dependencies=_protected)
api_router.include_router(tenant.router, dependencies=_protected)
api_router.include_router(admin_settings.router, dependencies=_protected)
api_router.include_router(demo_data.router, dependencies=_protected)
api_router.include_router(user.router, dependencies=_protected)
api_router.include_router(user_groups.router, dependencies=_protected)
api_router.include_router(workflow_executions.router, dependencies=_protected)
api_router.include_router(workflow_task_templates.router, dependencies=_protected)
api_router.include_router(workflow_tasks.router, dependencies=_protected)
api_router.include_router(workflows.router, dependencies=_protected)
