"""Use case service for DataSchema resources."""

from collections.abc import Sequence

from models.data_schema import DataSchemaCreate, DataSchemaRead, DataSchemaUpdate
from repositories.data_schema import DataSchemaRepository
from repositories.exceptions import NotFoundError
from repositories.query import FilterSpec, SortSpec


class DataSchemaService:
    """Application service orchestrating DataSchema operations."""

    def __init__(self, repo: DataSchemaRepository) -> None:
        """Initialize the service.

        Args:
            repo: Repository providing DataSchema persistence.
        """
        self._repo = repo

    async def get(self, schema_id: str) -> DataSchemaRead:
        """Return the DataSchema with the given ID.

        Raises:
            NotFoundError: If no schema exists with the given ID.
        """
        schema = await self._repo.get(schema_id)
        if schema is None:
            raise NotFoundError("DataSchema", schema_id)
        return schema

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[DataSchemaRead]:
        """Return a page of DataSchemas."""
        return await self._repo.list(
            limit=limit, offset=offset, sort=sort, filters=filters
        )

    async def create(self, data: DataSchemaCreate, *, user_id: str) -> DataSchemaRead:
        """Create a DataSchema.

        Raises:
            UniqueViolationError: If the tenant already has one by that name.
        """
        return await self._repo.create(data, user_id=user_id)

    async def update(
        self, schema_id: str, data: DataSchemaUpdate, *, user_id: str
    ) -> DataSchemaRead:
        """Apply a partial update.

        Raises:
            NotFoundError: If no schema exists with the given ID.
            UniqueViolationError: If the new name is taken.
            DataSchemaInUseError: If the fields would change in a way that
                disturbs a workflow or an unfinished run using them.
        """
        return await self._repo.update(schema_id, data, user_id=user_id)

    async def delete(self, schema_id: str) -> None:
        """Delete a DataSchema.

        Raises:
            NotFoundError: If no schema exists with the given ID.
            ReferencedError: If a task template, a published workflow, a run's
                task, or a record uses it.
        """
        await self._repo.delete(schema_id)
