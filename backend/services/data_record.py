"""Use case services for the data that runs collect through forms.

:class:`DataCollector` stores what a task's form was submitted with, as part of
taking the submission (:meth:`services.workflow_execution.WorkflowExecutionService.send_input`),
and what the agent copies from a tool's result.
:class:`DataRecordService` reads the records back across runs.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from infrastructure.data_collection import (
    assigned_fields,
    collected_values,
    collection_form_error,
    filled_by,
    missing_data,
    submission_times,
    tool_values,
)
from models.data_record import DataRecordRead
from models.data_schema import DataField, DataFilledBy, DataSchemaRead
from models.user import User
from models.workflow_task import WorkflowTaskRead, WorkflowTaskStatus
from repositories.data_record import DataRecordRepository
from repositories.data_schema import DataSchemaRepository
from repositories.exceptions import DataRecordValidationError, NotFoundError
from repositories.query import FilterSpec, SortSpec
from repositories.workflow_task import WorkflowTaskRepository
from services.workflow_execution_access import WorkflowExecutionAccessPolicy


class DataCollector:
    """Checks and stores the data a run's tasks collect."""

    def __init__(
        self,
        records: DataRecordRepository,
        schemas: DataSchemaRepository,
        tasks: WorkflowTaskRepository,
    ) -> None:
        """Initialize the collector.

        Args:
            records: Repository the values are merged into.
            schemas: Repository holding the schema a task collects for.
            tasks: Repository holding the run's tasks.
        """
        self._records = records
        self._schemas = schemas
        self._tasks = tasks

    async def _collected_by(
        self, task: WorkflowTaskRead | None
    ) -> tuple[DataSchemaRead, list[DataField]] | None:
        """Return the schema a task collects for and its fields, if it does."""
        if task is None or task.data_schema_id is None:
            return None
        schema = await self._schemas.get(task.data_schema_id)
        if schema is None:
            return None
        return schema, assigned_fields(schema.fields, task.data_field_keys)

    async def describe(
        self, execution_id: str, tasks: Iterable[WorkflowTaskRead]
    ) -> dict[str, dict[str, Any]]:
        """Describe what tasks of one run collect, for the agent.

        Reads each schema and its record once, however many tasks share them.

        Args:
            execution_id: The run the tasks belong to.
            tasks: The tasks.

        Returns:
            By the id of each task that collects data, the schema's name and
            description, the ``fields`` this task collects, the run's ``record``
            so far, and whether this task's form was ``submitted``.
        """
        described: dict[str, dict[str, Any]] = {}
        loaded: dict[str, tuple[DataSchemaRead | None, dict[str, Any]]] = {}
        for task in tasks:
            schema_id = task.data_schema_id
            if schema_id is None:
                continue
            if schema_id not in loaded:
                record = await self._records.get_for_execution(execution_id, schema_id)
                loaded[schema_id] = (
                    await self._schemas.get(schema_id),
                    record.data if record else {},
                )
            schema, data = loaded[schema_id]
            if schema is None:
                continue
            described[task.id] = {
                "name": schema.name,
                "description": schema.description,
                "fields": [
                    f.model_dump(mode="json")
                    for f in assigned_fields(schema.fields, task.data_field_keys)
                ],
                "record": data,
                "submitted": task.data_submitted_at is not None,
            }
        return described

    async def form_error(
        self, arguments: str, task_id: str, session_id: str
    ) -> str | None:
        """Tell why a form drawn in a session cannot collect a task's data.

        Args:
            arguments: The ``render_a2ui`` call's arguments.
            task_id: The task its ``surfaceId`` names.
            session_id: The session that drew it.

        Returns:
            What the agent has to change, or ``None`` when the form is sound.
        """
        task = await self._tasks.get(task_id)
        if task is not None and task.session_id != session_id:
            task = None
        collected = await self._collected_by(task)
        fields = filled_by(collected[1], DataFilledBy.form) if collected else []
        return collection_form_error(arguments, task, fields)

    async def store(
        self, session_id: str, task_id: str, content: str, *, user_id: str
    ) -> None:
        """Store the values a task's form was submitted with.

        Stores nothing unless the task is in progress in the session that drew the
        form: one that kept failing its check is left open, whatever task it names,
        and a task may have ended since. The answer then only reaches the agent.

        Does not commit: the caller queues the answer in the same transaction, so
        either both happen or neither.

        Args:
            session_id: The session that drew the form.
            task_id: The task the form was drawn for, as recorded at the time.
            content: The form's answer, as the browser sent it.
            user_id: Who submitted it.

        Raises:
            DataRecordValidationError: If a value does not fit the schema.
        """
        task = await self._tasks.get(task_id)
        if (
            task is None
            or task.session_id != session_id
            or task.status is not WorkflowTaskStatus.in_progress
        ):
            return
        collected = await self._collected_by(task)
        if collected is None:
            return
        schema, fields = collected
        entered = filled_by(fields, DataFilledBy.form)
        values, errors = collected_values(content, entered)
        if errors:
            raise DataRecordValidationError("; ".join(errors))
        await self._records.merge(
            task.workflow_execution_id,
            schema.id,
            task_id=task.id,
            # A field left empty is cleared.
            values={
                **dict.fromkeys(f.key for f in entered),
                **values,
                **submission_times(fields),
            },
            user_id=user_id,
        )
        await self._tasks.mark_data_submitted(task.id, user_id=user_id)

    async def store_tool_result(
        self,
        task: WorkflowTaskRead,
        events: Sequence[Any],
        server_id: str,
        tool_name: str,
        places: Mapping[str, Any],
        *,
        user_id: str,
    ) -> tuple[dict[str, Any], list[str]]:
        """Store values of a tool's result as data a task collects.

        Does not commit. Nothing is stored when anything is wrong.

        Args:
            task: The task.
            events: The calling ADK session's events, oldest first.
            server_id: The MCP server of the tool.
            tool_name: The tool.
            places: Where each value is; see
                :func:`infrastructure.data_collection.tool_values`.
            user_id: Whom the run acts for.

        Returns:
            The stored values by field key, and what is wrong.
        """
        collected = await self._collected_by(task)
        if collected is None:
            return {}, ["the task collects no data"]
        schema, fields = collected
        values, errors = tool_values(
            events,
            server_id,
            tool_name,
            places,
            filled_by(fields, DataFilledBy.tool),
            task.started_at,
        )
        if errors:
            return {}, errors
        # With no form to be submitted, storing this is the submission.
        times = {} if filled_by(fields, DataFilledBy.form) else submission_times(fields)
        await self._records.merge(
            task.workflow_execution_id,
            schema.id,
            task_id=task.id,
            values={**values, **times},
            user_id=user_id,
            tool_name=tool_name,
        )
        return values, []

    async def finish(
        self, task: WorkflowTaskRead, tool_mocks: list[dict[str, Any]], *, user_id: str
    ) -> str | None:
        """Tell what a task still has to collect before it can be completed.

        When nothing is missing, sets the submission times nothing has set yet: a
        task may have neither a form nor a tool's result to set them with. Does not
        commit; the caller completes the task in the same transaction.

        Args:
            task: The task about to be completed.
            tool_mocks: The tool mocks of its run.
            user_id: Who completes it, or whom the run acts for.

        Returns:
            What is missing, or ``None``.
        """
        collected = await self._collected_by(task)
        if collected is None:
            return None
        schema, fields = collected
        record = await self._records.get_for_execution(
            task.workflow_execution_id, schema.id
        )
        data = record.data if record else {}
        missing = missing_data(task, fields, data, tool_mocks)
        if missing is not None:
            return missing
        times = {k: v for k, v in submission_times(fields).items() if k not in data}
        if times:
            await self._records.merge(
                task.workflow_execution_id,
                schema.id,
                task_id=task.id,
                values=times,
                user_id=user_id,
            )
        return None


class DataRecordService:
    """Application service reading collected data across runs."""

    def __init__(
        self,
        records: DataRecordRepository,
        schemas: DataSchemaRepository,
        access: WorkflowExecutionAccessPolicy,
    ) -> None:
        """Initialize the service.

        Args:
            records: Repository providing the records, already restricted by the
                caller's access-control tags.
            schemas: Repository holding the schemas.
            access: Policy resolving the groups a caller approves for.
        """
        self._records = records
        self._schemas = schemas
        self._access = access

    async def list(
        self,
        schema_id: str,
        *,
        limit: int,
        offset: int,
        caller: User,
        caller_roles: Collection[str],
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[DataRecordRead]:
        """Return a page of the records collected for a schema.

        Args:
            schema_id: The schema whose records to list.
            limit: Maximum number of records to return.
            offset: Number of records to skip.
            caller: The authenticated user requesting the list.
            caller_roles: The caller's effective roles.
            sort: Ordering instructions.
            filters: Field filters, including ``data.<key>`` ones.

        Raises:
            NotFoundError: If the schema does not exist.
        """
        schema = await self._schemas.get(schema_id)
        if schema is None:
            raise NotFoundError("DataSchema", schema_id)
        user_id, group_ids = await self._access.list_scope(caller, caller_roles)
        return await self._records.list(
            schema_id,
            schema.fields,
            limit=limit,
            offset=offset,
            sort=sort,
            filters=filters,
            visible_to_user_id=user_id,
            visible_to_group_ids=group_ids,
        )

    async def get(
        self, record_id: str, *, caller: User, caller_roles: Collection[str]
    ) -> DataRecordRead:
        """Return one record.

        Raises:
            NotFoundError: If there is none the caller may read.
        """
        user_id, group_ids = await self._access.list_scope(caller, caller_roles)
        record = await self._records.get(
            record_id, visible_to_user_id=user_id, visible_to_group_ids=group_ids
        )
        if record is None:
            raise NotFoundError("DataRecord", record_id)
        return record
