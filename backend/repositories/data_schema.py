"""DataSchema repository: Protocol interface and SQLModel-backed implementation."""

from collections.abc import Sequence
from typing import Any, Protocol

from sqlalchemy import Text, cast
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from models.data_schema import (
    DataSchema,
    DataSchemaCreate,
    DataSchemaRead,
    DataSchemaUpdate,
    is_safe_change,
)
from models.workflow_execution import WorkflowExecution
from models.workflow_published_version import (
    WorkflowPublishedVersion,
    latest_version_clause,
)
from models.workflow_task import WorkflowTask
from models.workflow_task_template import WorkflowTaskTemplate
from repositories._integrity import is_foreign_key_error
from repositories._scoped import TenantScopedRepository
from repositories.exceptions import (
    DataSchemaInUseError,
    ForeignKeyViolationError,
    NotFoundError,
    ReferencedError,
    UniqueViolationError,
)
from repositories.query import FilterSpec, SortSpec, apply_filters, apply_sort


class DataSchemaRepository(Protocol):
    """Interface for DataSchema persistence operations."""

    async def get(self, schema_id: str) -> DataSchemaRead | None: ...

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[DataSchemaRead]: ...

    async def create(
        self, data: DataSchemaCreate, *, user_id: str
    ) -> DataSchemaRead: ...

    async def update(
        self, schema_id: str, data: DataSchemaUpdate, *, user_id: str
    ) -> DataSchemaRead: ...

    async def delete(self, schema_id: str) -> None: ...


class SqlDataSchemaRepository(TenantScopedRepository[DataSchema]):
    """SQLModel-backed implementation of DataSchemaRepository."""

    model = DataSchema

    async def get(self, schema_id: str) -> DataSchemaRead | None:
        """Return the DataSchema with the given ID, or ``None`` if missing."""
        schema = await self._get_scoped(schema_id)
        return DataSchemaRead.from_schema(schema) if schema else None

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[DataSchemaRead]:
        """Return a page of DataSchemas, newest first by default."""
        stmt = self._scoped(select(DataSchema))
        stmt = apply_filters(stmt, DataSchema, filters, readable=DataSchemaRead)
        stmt = apply_sort(
            stmt,
            DataSchema,
            sort,
            default=[col(DataSchema.created_at).desc()],
            readable=DataSchemaRead,
        )
        result = await self._db.exec(stmt.limit(limit).offset(offset))
        return [DataSchemaRead.from_schema(s) for s in result.all()]

    async def create(self, data: DataSchemaCreate, *, user_id: str) -> DataSchemaRead:
        """Create a DataSchema, raising UniqueViolationError on a duplicate name."""
        schema = DataSchema.model_validate(
            {
                **_columns(data.model_dump(mode="json")),
                "tenant_id": self._require_tenant(),
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        return await self._save(schema, user_id)

    async def update(
        self, schema_id: str, data: DataSchemaUpdate, *, user_id: str
    ) -> DataSchemaRead:
        """Apply a partial update.

        Raises:
            NotFoundError: If the schema does not exist.
            UniqueViolationError: If the new name is taken.
            DataSchemaInUseError: If the fields would change in a way that
                disturbs something collecting data for them.
        """
        self._require_tenant()
        schema = await self._get_scoped(schema_id)
        if schema is None:
            raise NotFoundError("DataSchema", schema_id)
        update = _columns(data.model_dump(mode="json", exclude_unset=True))
        # A null name or field list is no change; a null description clears it.
        for name in ("name", "field_defs"):
            if update.get(name, "") is None:
                del update[name]
        if (
            data.fields is not None
            and not is_safe_change(
                DataSchemaRead.from_schema(schema).fields, data.fields
            )
            and await self._collects(schema_id)
        ):
            raise DataSchemaInUseError(schema_id)
        schema.sqlmodel_update(update)
        schema.updated_by = user_id
        return await self._save(schema, user_id)

    async def delete(self, schema_id: str) -> None:
        """Delete the DataSchema, raising ReferencedError while anything uses it."""
        self._require_tenant()
        schema = await self._get_scoped(schema_id)
        if schema is None:
            raise NotFoundError("DataSchema", schema_id)
        in_use = "DataSchema is used by workflows, runs, or collected data"
        if await self._is_published(schema_id):
            raise ReferencedError(in_use)
        await self._db.delete(schema)
        try:
            await self._db.commit()
        except IntegrityError as e:
            await self._db.rollback()
            raise ReferencedError(in_use) from e

    async def _is_published(self, schema_id: str) -> bool:
        """Whether a workflow's latest published version collects for a schema.

        A snapshot names the schema inside its JSON, which no foreign key covers.
        """
        stmt = select(WorkflowPublishedVersion.id).where(
            WorkflowPublishedVersion.tenant_id == self._require_tenant(),
            latest_version_clause(WorkflowPublishedVersion),
            # An id is unique enough to be looked for in the text.
            cast(col(WorkflowPublishedVersion.templates), Text).contains(schema_id),
        )
        return (await self._db.exec(stmt.limit(1))).first() is not None

    async def _collects(self, schema_id: str) -> bool:
        """Whether a workflow or an unfinished run collects data for a schema."""
        # ponytail: checked, then written; lock the schema row in every writer that
        # binds one if a developer ever edits it while another binds it.
        for stmt in (
            select(WorkflowTaskTemplate.id).where(
                WorkflowTaskTemplate.data_schema_id == schema_id
            ),
            select(WorkflowTask.id)
            .join(
                WorkflowExecution,
                col(WorkflowExecution.id) == col(WorkflowTask.workflow_execution_id),
            )
            .where(
                WorkflowTask.data_schema_id == schema_id,
                col(WorkflowExecution.finished_at).is_(None),
            ),
        ):
            if (await self._db.exec(stmt.limit(1))).first() is not None:
                return True
        return await self._is_published(schema_id)

    async def _save(self, schema: DataSchema, user_id: str) -> DataSchemaRead:
        """Commit ``schema``, translating a violated constraint."""
        name = schema.name
        self._db.add(schema)
        try:
            await self._db.commit()
        except IntegrityError as e:
            await self._db.rollback()
            if is_foreign_key_error(e):
                raise ForeignKeyViolationError("User", user_id) from e
            raise UniqueViolationError("DataSchema", "name", name) from e
        await self._db.refresh(schema)
        return DataSchemaRead.from_schema(schema)


def _columns(payload: dict[str, Any]) -> dict[str, Any]:
    """Rename a payload's ``fields`` to the column holding them."""
    if "fields" in payload:
        payload["field_defs"] = payload.pop("fields")
    return payload
