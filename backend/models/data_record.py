"""DataRecord data model: what one run collected for one DataSchema.

A run has at most one record per schema. Every task of the run that binds the
schema fills in its own fields of that record, so it may be completed step by
step by different people: whoever requested the work, an approver, whoever did
it. The values come from the forms people submit, from the results of the tools a
task called, and from the server's clock. The server checks each one
(:mod:`infrastructure.data_collection`); the agent only says where in a tool's
result a value is, never the value, and the REST API writes none.
"""

from datetime import datetime
from typing import Any

from pydantic.alias_generators import to_camel
from sqlalchemy import Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.base import BaseEntity, JSONColumn
from models.tenant_scoped import TenantScoped

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)


class DataFieldSource(SQLModel):
    """Where a stored value came from.

    Attributes:
        user_id: Who entered it, or, for a tool's result, whom the run acted for.
        task_id: The workflow task it was collected in.
        at: When it was stored.
        tool_name: The MCP tool whose result it was copied from, if one.
    """

    model_config = _alias_config
    user_id: str
    task_id: str
    at: datetime
    tool_name: str | None = None


class DataRecord(TenantScoped, BaseEntity, table=True):
    """Database-persisted record, deleted together with its run.

    ``data`` maps field keys to values, and ``sources`` the same keys to a
    :class:`DataFieldSource` dump. A field nobody has filled in yet is in
    neither.
    """

    __tablename__ = "data_records"
    __table_args__ = (
        UniqueConstraint(
            "workflow_execution_id",
            "data_schema_id",
            name="uq_data_records_workflow_execution_id_data_schema_id",
        ),
        # Serves the list, which is one schema's records, newest first.
        Index(
            "ix_data_records_data_schema_id_created_at", "data_schema_id", "created_at"
        ),
    )

    data_schema_id: str = Field(foreign_key="data_schemas.id", ondelete="RESTRICT")
    workflow_execution_id: str = Field(
        foreign_key="workflow_executions.id", ondelete="CASCADE"
    )
    data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONColumn, nullable=False)
    )
    sources: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONColumn, nullable=False)
    )


class DataRecordRead(BaseEntity):
    """Read view of a DataRecord returned by the API."""

    model_config = _alias_config
    tenant_id: str
    data_schema_id: str
    workflow_execution_id: str
    data: dict[str, Any] = {}
    sources: dict[str, DataFieldSource] = {}
