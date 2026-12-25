"""Super-admin routes over the caller's general-agent ADK sessions.

Lists them, reads one's messages, and deletes one. Every route is gated behind
the ``super_admin`` role and scoped to the acting tenant's ADK app name.
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from google.adk.sessions.base_session_service import GetSessionConfig

from dependencies.auth import CurrentTenantIdDep, CurrentUserIdDep
from dependencies.authz import require_roles
from dependencies.context import APP_NAME, ApiMetaDep
from dependencies.singletons import SessionServiceDep
from infrastructure.agent import SESSION_TITLE_KEY, tenant_app_name
from infrastructure.turn_context import visible_messages
from models.response import ApiResponse
from models.session import Session
from models.user import Role
from repositories.exceptions import NotFoundError

router = APIRouter(prefix="/sessions", tags=["sessions"])

#: Route dependency gating every session route behind the ``super_admin`` role.
_requires_super_admin = [Depends(require_roles(Role.super_admin))]


@router.get(
    "", response_model=ApiResponse[list[Session]], dependencies=_requires_super_admin
)
async def list_sessions(
    user_id: CurrentUserIdDep,
    tenant_id: CurrentTenantIdDep,
    session_service: SessionServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[Session]]:
    """List all sessions for a user."""
    response = await session_service.list_sessions(
        app_name=tenant_app_name(APP_NAME, tenant_id),
        user_id=user_id,
    )
    items = [
        Session(
            id=s.id,
            user_id=s.user_id,
            last_update_time=datetime.fromtimestamp(s.last_update_time, tz=UTC),
            title=(s.state or {}).get(SESSION_TITLE_KEY),
        )
        for s in response.sessions
    ]
    return ApiResponse(meta=meta, data=items)


@router.get(
    "/{session_id}",
    response_model=ApiResponse[Session],
    dependencies=_requires_super_admin,
)
async def get_session(
    session_id: str,
    user_id: CurrentUserIdDep,
    tenant_id: CurrentTenantIdDep,
    session_service: SessionServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[Session]:
    """Get a single session by ID."""
    session = await session_service.get_session(
        app_name=tenant_app_name(APP_NAME, tenant_id),
        user_id=user_id,
        session_id=session_id,
    )
    if session is None:
        raise NotFoundError("Session", session_id)
    item = Session(
        id=session.id,
        user_id=session.user_id,
        last_update_time=datetime.fromtimestamp(session.last_update_time, tz=UTC),
        title=(session.state or {}).get(SESSION_TITLE_KEY),
    )
    return ApiResponse(meta=meta, data=item)


@router.get(
    "/{session_id}/messages",
    response_model=ApiResponse[list[dict[str, Any]]],
    dependencies=_requires_super_admin,
)
async def get_session_messages(
    session_id: str,
    user_id: CurrentUserIdDep,
    tenant_id: CurrentTenantIdDep,
    session_service: SessionServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[dict[str, Any]]]:
    """Get message history for a session.

    Messages come from ``ag_ui.core.Message`` (a discriminated union of role-
    tagged variants). They are serialized to plain dicts here so OpenAPI does
    not embed the entire union signature into the response schema name.
    Clients narrow the dicts back to typed ``Message`` values themselves.
    """
    session = await session_service.get_session(
        app_name=tenant_app_name(APP_NAME, tenant_id),
        user_id=user_id,
        session_id=session_id,
    )
    if session is None:
        raise NotFoundError("Session", session_id)
    messages = visible_messages(session.events)
    return ApiResponse(
        meta=meta,
        data=[m.model_dump(mode="json", by_alias=True) for m in messages],
    )


@router.delete(
    "/{session_id}",
    response_model=ApiResponse[None],
    dependencies=_requires_super_admin,
)
async def delete_session(
    session_id: str,
    user_id: CurrentUserIdDep,
    tenant_id: CurrentTenantIdDep,
    session_service: SessionServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    """Delete a session, answering 404 when it does not exist.

    The existence check reads the session without its events, which a long
    conversation would otherwise load in full just to be thrown away.
    """
    scoped_app_name = tenant_app_name(APP_NAME, tenant_id)
    session = await session_service.get_session(
        app_name=scoped_app_name,
        user_id=user_id,
        session_id=session_id,
        config=GetSessionConfig(num_recent_events=0),
    )
    if session is None:
        raise NotFoundError("Session", session_id)
    await session_service.delete_session(
        app_name=scoped_app_name,
        user_id=user_id,
        session_id=session_id,
    )
    return ApiResponse(meta=meta, data=None)
