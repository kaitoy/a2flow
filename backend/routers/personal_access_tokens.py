"""Endpoints for issuing, listing, and revoking personal access tokens.

No route is role-gated: an ``admin`` manages every token of the tenant and
anyone else only their own, which :class:`services.personal_access_token.PersonalAccessTokenService`
decides. The router is mounted without ``require_password_changed`` (see
:mod:`routers`), so a user who must still change an admin-chosen password can
issue tokens too. A token itself can never reach these routes:
``personal-access-tokens`` is not a :class:`~models.personal_access_token.PatResource`,
so :func:`dependencies.auth.get_session_user` refuses it.
"""

from fastapi import APIRouter, status

from dependencies.auth import CurrentTenantIdDep, CurrentUserDep, EffectiveRolesDep
from dependencies.context import ApiMetaDep, FilterDep, PaginationDep, SortDep
from dependencies.service import PersonalAccessTokenServiceDep
from models.personal_access_token import (
    PersonalAccessTokenCreate,
    PersonalAccessTokenCreated,
    PersonalAccessTokenRead,
)
from models.response import ApiResponse

router = APIRouter(prefix="/personal-access-tokens", tags=["personal-access-tokens"])


@router.get("", response_model=ApiResponse[list[PersonalAccessTokenRead]])
async def list_personal_access_tokens(
    service: PersonalAccessTokenServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[PersonalAccessTokenRead]]:
    """List tokens: every token of the tenant for an admin, else the caller's own.

    Accepts the shared ``limit`` / ``offset`` / ``s`` / ``q`` list query
    parameters; ``?q=userId:eq:<id>`` lists one user's tokens.
    """
    items = await service.list(
        caller=caller,
        caller_roles=caller_roles,
        limit=pagination.limit,
        offset=pagination.offset,
        sort=sort.sort,
        filters=filters.filters,
    )
    return ApiResponse(meta=meta, data=items)


@router.post(
    "",
    response_model=ApiResponse[PersonalAccessTokenCreated],
    status_code=status.HTTP_201_CREATED,
)
async def create_personal_access_token(
    data: PersonalAccessTokenCreate,
    service: PersonalAccessTokenServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    tenant_id: CurrentTenantIdDep,
    meta: ApiMetaDep,
) -> ApiResponse[PersonalAccessTokenCreated]:
    """Issue a token. The response carries the raw token, which is never shown again.

    Raises HTTP 403 when a non-admin issues one to someone else, or to
    themselves while their tenant does not allow it, and 404 when the owner is
    not a user of this tenant.
    """
    created = await service.create(
        data, caller=caller, caller_roles=caller_roles, tenant_id=tenant_id
    )
    return ApiResponse(meta=meta, data=created)


@router.delete("/{token_id}", response_model=ApiResponse[None])
async def delete_personal_access_token(
    token_id: str,
    service: PersonalAccessTokenServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    """Revoke a token. Raises HTTP 404 if it is missing or someone else's for a non-admin."""
    await service.delete(token_id, caller=caller, caller_roles=caller_roles)
    return ApiResponse(meta=meta, data=None)
