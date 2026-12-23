"""Read API for the data workflow runs collected, across runs.

Read-only: a record is written only by submitting the forms of a run's tasks. A
caller sees the records of the runs they see in ``GET /workflow-executions`` --
every run of the tenant for an ``admin``. Draft runs are left out.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from dependencies.auth import CurrentUserDep, EffectiveRolesDep
from dependencies.context import ApiMetaDep, FilterDep, PaginationDep, SortDep
from dependencies.service import DataRecordServiceDep
from models.data_record import DataRecordRead
from models.response import ApiResponse

router = APIRouter(prefix="/data-records", tags=["data-records"])


@router.get("", response_model=ApiResponse[list[DataRecordRead]])
async def list_data_records(
    schema: Annotated[str, Query(description="Id of the data schema")],
    service: DataRecordServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    pagination: PaginationDep,
    sort: SortDep,
    filters: FilterDep,
    meta: ApiMetaDep,
) -> ApiResponse[list[DataRecordRead]]:
    """Return a page of the records collected for one schema, newest first.

    Besides the record's own fields, ``q`` takes ``data.<key>``: a text field by
    ``like``, ``eq`` or ``in``, a choice field by ``eq`` or ``in``.
    """
    items = await service.list(
        schema,
        limit=pagination.limit,
        offset=pagination.offset,
        caller=caller,
        caller_roles=caller_roles,
        sort=sort.sort,
        filters=filters.filters,
    )
    return ApiResponse(meta=meta, data=items)


@router.get("/{record_id}", response_model=ApiResponse[DataRecordRead])
async def get_data_record(
    record_id: str,
    service: DataRecordServiceDep,
    caller: CurrentUserDep,
    caller_roles: EffectiveRolesDep,
    meta: ApiMetaDep,
) -> ApiResponse[DataRecordRead]:
    """Return one record, or HTTP 404 when the caller may not read its run."""
    record = await service.get(record_id, caller=caller, caller_roles=caller_roles)
    return ApiResponse(meta=meta, data=record)
