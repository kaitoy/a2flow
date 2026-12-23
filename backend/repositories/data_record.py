"""DataRecord repository: Protocol interface and SQLModel-backed implementation.

A record is gated like the run it belongs to: by the access-control tags the
run copied from its workflow, and, for a caller who is not an admin, by taking
part in the run (:func:`repositories.workflow_execution.participant_clause`).
Records of draft runs are test data and are never read back across runs.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import ColumnElement
from sqlalchemy.dialects import postgresql, sqlite
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from models.data_record import DataFieldSource, DataRecord, DataRecordRead
from models.data_schema import DataField, DataFieldType
from models.tag import WorkflowExecutionTag
from models.workflow_execution import WorkflowExecution
from repositories._scoped import TenantScopedRepository
from repositories.exceptions import QueryValidationError
from repositories.query import FilterSpec, SortSpec, apply_filters, apply_sort
from repositories.tags import TagLinks
from repositories.workflow_execution import participant_clause

#: What a filter on a collected value names its field with, as in ``data.region``.
DATA_FILTER_PREFIX = "data."

#: The operators such a filter takes, by the field's type; other types take none.
_DATA_FILTER_OPS = {
    DataFieldType.string: ("like", "eq", "in"),
    DataFieldType.choice: ("eq", "in"),
}


class DataRecordRepository(Protocol):
    """Interface for DataRecord persistence operations."""

    async def get(
        self,
        record_id: str,
        *,
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
    ) -> DataRecordRead | None: ...

    async def get_for_execution(
        self, execution_id: str, schema_id: str
    ) -> DataRecordRead | None: ...

    async def list(
        self,
        schema_id: str,
        fields: Sequence[DataField],
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
    ) -> list[DataRecordRead]: ...

    async def merge(
        self,
        execution_id: str,
        schema_id: str,
        *,
        task_id: str,
        values: Mapping[str, Any],
        user_id: str,
        tool_name: str | None = None,
    ) -> None: ...


class SqlDataRecordRepository(TenantScopedRepository[DataRecord]):
    """SQLModel-backed implementation of DataRecordRepository."""

    model = DataRecord

    def __init__(
        self,
        session: AsyncSession,
        *,
        tenant_id: str | None,
        access_tag_ids: frozenset[str] | None = None,
    ) -> None:
        """Store the session, the tenant scope, and the tag visibility helper.

        Args:
            session: The session to run queries on.
            tenant_id: Tenant every query is filtered by, or ``None`` for a
                platform-scoped read across every tenant.
            access_tag_ids: Ids of the tags the caller holds through their
                groups; ``None`` is unrestricted (see
                :class:`repositories.tags.TagLinks`).
        """
        super().__init__(session, tenant_id=tenant_id)
        self._tags = TagLinks(
            session,
            WorkflowExecutionTag,
            tenant_id=tenant_id,
            access_tag_ids=access_tag_ids,
        )

    def _visibility_clause(self) -> ColumnElement[bool] | None:
        """Hide records whose run is gated by a tag the caller does not hold."""
        return self._tags.visibility_clause(col(DataRecord.workflow_execution_id))

    def _readable(
        self, user_id: str | None, group_ids: Sequence[str]
    ) -> SelectOfScalar[DataRecord]:
        """Select the records of the non-draft runs a caller may read."""
        runs = select(WorkflowExecution.id).where(
            col(WorkflowExecution.is_draft).is_(False)
        )
        if user_id is not None:
            runs = runs.where(participant_clause(user_id, group_ids, self._tenant_id))
        return self._scoped(
            select(DataRecord).where(col(DataRecord.workflow_execution_id).in_(runs))
        )

    async def get(
        self,
        record_id: str,
        *,
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
    ) -> DataRecordRead | None:
        """Return the record with the given ID if the caller may read it.

        Args:
            record_id: Identifier of the record.
            visible_to_user_id: Restrict to runs this user takes part in;
                ``None`` for an admin.
            visible_to_group_ids: The groups they are an eligible approver for.
        """
        stmt = self._readable(visible_to_user_id, visible_to_group_ids).where(
            col(DataRecord.id) == record_id
        )
        return _to_read((await self._db.exec(stmt)).first())

    async def get_for_execution(
        self, execution_id: str, schema_id: str
    ) -> DataRecordRead | None:
        """Return what a run has collected for a schema so far, draft or not."""
        stmt = self._scoped(
            select(DataRecord).where(
                col(DataRecord.workflow_execution_id) == execution_id,
                col(DataRecord.data_schema_id) == schema_id,
            )
        )
        return _to_read((await self._db.exec(stmt)).first())

    async def list(
        self,
        schema_id: str,
        fields: Sequence[DataField],
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        visible_to_user_id: str | None = None,
        visible_to_group_ids: Sequence[str] = (),
    ) -> list[DataRecordRead]:
        """Return a page of a schema's records, newest first by default.

        Args:
            schema_id: The schema whose records to list.
            fields: Its fields, which ``data.<key>`` filters may name: a text
                field by ``like``, ``eq`` or ``in``, a choice field by ``eq`` or
                ``in``.
            limit: Maximum number of records.
            offset: Number of records to skip.
            sort: Sort specifications, over the record's own columns.
            filters: Filter specifications, applied as a conjunction.
            visible_to_user_id: See :meth:`get`.
            visible_to_group_ids: See :meth:`get`.

        Raises:
            QueryValidationError: If a filter names an unknown field, or one
                that cannot be filtered that way.
        """
        stmt = self._readable(visible_to_user_id, visible_to_group_ids).where(
            col(DataRecord.data_schema_id) == schema_id
        )
        types = {f.key: f.type for f in fields}
        own = []
        for spec in filters:
            if not spec.field.startswith(DATA_FILTER_PREFIX):
                own.append(spec)
                continue
            key = spec.field.removeprefix(DATA_FILTER_PREFIX)
            if key not in types or spec.op not in _DATA_FILTER_OPS.get(types[key], ()):
                raise QueryValidationError(f"Cannot filter {spec.field!r} this way")
            text = col(DataRecord.data)[key].as_string()
            if spec.op == "like":
                stmt = stmt.where(text.ilike(f"%{spec.value}%"))
            else:
                values = spec.value.split(",") if spec.op == "in" else [spec.value]
                stmt = stmt.where(text.in_(values))
        stmt = apply_filters(stmt, DataRecord, own, readable=DataRecordRead)
        stmt = apply_sort(
            stmt,
            DataRecord,
            sort,
            default=[col(DataRecord.created_at).desc()],
            readable=DataRecordRead,
        )
        result = await self._db.exec(stmt.limit(limit).offset(offset))
        return [DataRecordRead.model_validate(r.model_dump()) for r in result.all()]

    async def merge(
        self,
        execution_id: str,
        schema_id: str,
        *,
        task_id: str,
        values: Mapping[str, Any],
        user_id: str,
        tool_name: str | None = None,
    ) -> None:
        """Write a task's fields into its run's record, creating it if needed.

        Branches of a run may submit at once: the row is created if absent and
        then locked, so each merges its own fields into what the other wrote.
        Leaves the commit to the caller.

        Args:
            execution_id: The run.
            schema_id: The schema collected for.
            task_id: The task collecting the values.
            values: The checked values by key; ``None`` clears a field.
            user_id: Who submitted them, or whom the run acts for.
            tool_name: The tool whose result the values are from, if one.
        """
        new = DataRecord(
            tenant_id=self._require_tenant(),
            workflow_execution_id=execution_id,
            data_schema_id=schema_id,
            created_by=user_id,
            updated_by=user_id,
        )
        dialect = self._db.get_bind().dialect.name
        insert = (postgresql if dialect == "postgresql" else sqlite).insert
        await self._db.exec(
            insert(DataRecord)
            .values(**new.model_dump())
            .on_conflict_do_nothing(
                index_elements=["workflow_execution_id", "data_schema_id"]
            )
        )
        record = (
            await self._db.exec(
                select(DataRecord)
                .where(
                    col(DataRecord.workflow_execution_id) == execution_id,
                    col(DataRecord.data_schema_id) == schema_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
        source = DataFieldSource(
            user_id=user_id,
            task_id=task_id,
            at=datetime.now(UTC),
            tool_name=tool_name,
        ).model_dump(mode="json", by_alias=True)
        # Rebound, not mutated: SQLAlchemy does not track changes inside JSON.
        written = {k: v for k, v in values.items() if v is not None}
        record.data = {
            **{k: v for k, v in record.data.items() if k not in values},
            **written,
        }
        record.sources = {
            **{k: v for k, v in record.sources.items() if k not in values},
            **dict.fromkeys(written, source),
        }
        record.updated_by = user_id
        self._db.add(record)
        await self._db.flush()


def _to_read(record: DataRecord | None) -> DataRecordRead | None:
    """Build the read view of a record, if there is one."""
    return DataRecordRead.model_validate(record.model_dump()) if record else None
