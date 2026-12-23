"""CRUD endpoints for DataSchema resources.

Reads are open to every authenticated user, who needs a schema's fields to read
the data collected for it. Writes take ``developer``, who binds schemas to
workflows, or ``admin``.
"""

from fastapi import APIRouter, Depends

from dependencies.auth import CurrentUserIdDep
from dependencies.authz import require_roles
from dependencies.context import ApiMetaDep, FilterDep, PaginationDep, SortDep
from dependencies.service import DataSchemaServiceDep
from models.data_schema import DataSchemaCreate, DataSchemaRead, DataSchemaUpdate
from models.response import ApiResponse
from models.user import Role

router = APIRouter(prefix="/data-schemas", tags=["data-schemas"])

#: Route dependency gating writes behind the ``admin`` or ``developer`` role.
_requires_write = [Depends(require_roles(Role.admin, Role.developer))]


@router.post(
    "",
    response_model=ApiResponse[DataSchemaRead],
    status_code=201,
    dependencies=_requires_write,
)
async def create_data_schema(
    body: DataSchemaCreate,
    service: DataSchemaServiceDep,
    user_id: CurrentUserIdDep,
    meta: ApiMetaDep,
) -> ApiResponse[DataSchemaRead]:
    """Register a data schema."""
    return ApiResponse(meta=meta, data=await service.create(body, user_id=user_id))


@router.get("", response_model=ApiResponse[list[DataSchemaRead]])
async def list_data_schemas(
    service: DataSchemaServiceDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[DataSchemaRead]]:
    """Return a page of data schemas."""
    items = await service.list(
        limit=pagination.limit,
        offset=pagination.offset,
        sort=sort.sort,
        filters=filters.filters,
    )
    return ApiResponse(meta=meta, data=items)


@router.get("/{schema_id}", response_model=ApiResponse[DataSchemaRead])
async def get_data_schema(
    schema_id: str, service: DataSchemaServiceDep, meta: ApiMetaDep
) -> ApiResponse[DataSchemaRead]:
    """Return one data schema."""
    return ApiResponse(meta=meta, data=await service.get(schema_id))


@router.patch(
    "/{schema_id}",
    response_model=ApiResponse[DataSchemaRead],
    dependencies=_requires_write,
)
async def update_data_schema(
    schema_id: str,
    body: DataSchemaUpdate,
    service: DataSchemaServiceDep,
    user_id: CurrentUserIdDep,
    meta: ApiMetaDep,
) -> ApiResponse[DataSchemaRead]:
    """Update a data schema; HTTP 409 on an unsafe change to fields in use."""
    updated = await service.update(schema_id, body, user_id=user_id)
    return ApiResponse(meta=meta, data=updated)


@router.delete(
    "/{schema_id}", response_model=ApiResponse[None], dependencies=_requires_write
)
async def delete_data_schema(
    schema_id: str, service: DataSchemaServiceDep, meta: ApiMetaDep
) -> ApiResponse[None]:
    """Delete a data schema nothing uses; HTTP 409 while something does."""
    await service.delete(schema_id)
    return ApiResponse(meta=meta, data=None)
