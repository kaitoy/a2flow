"""DataSchema data models: the registered shape of the data a workflow collects.

A DataSchema is a tenant-scoped, flat list of fields. A workflow's task template
binds one (``data_schema_id``) together with the fields that task collects
(``data_field_keys``); the run's task then has a person fill those in through a
form, and the server stores them in the run's :class:`models.data_record.DataRecord`
for that schema. Several tasks may bind the same schema, each filling in its own
part of one record.

While a workflow or an unfinished run uses a schema, its fields can only change in
ways that disturb neither (:func:`is_safe_change`). Values already stored are never
rewritten.
"""

from collections.abc import Sequence
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import StringConstraints, field_validator, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import Column, UniqueConstraint
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.base import BaseEntity, JSONColumn
from models.constraints import DescText, EntityName, ShortText
from models.tenant_scoped import TenantScoped

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)

MAX_DATA_FIELDS = 50
"""Most fields one schema may have."""

MAX_DATA_FIELD_OPTIONS = 200
"""Most options one ``choice`` field may offer."""

#: Name of a field within its schema: an identifier, since forms bind to it by path.
DataFieldKey = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
]


class DataFieldType(StrEnum):
    """What kind of value a field holds."""

    string = "string"
    number = "number"
    boolean = "boolean"
    date = "date"
    datetime = "datetime"
    choice = "choice"


class DataFilledBy(StrEnum):
    """Where a field's value comes from."""

    form = "form"
    """A person enters it in the task's form."""

    tool = "tool"
    """The server copies it from the result of an MCP tool the task called."""

    submission_time = "submission_time"
    """The server sets it when the task's other data is stored."""


class DataField(SQLModel):
    """One field of a DataSchema.

    Attributes:
        key: The name values are stored under, unique within the schema.
        label: What people see: a column header, a form's label.
        type: What kind of value it holds.
        required: Whether the task that collects the field has to get a value.
        options: The values a ``choice`` field allows; empty for other types.
        filled_by: Where the value comes from. Only a ``datetime`` can be a
            submission time, and nobody enters one in a form.
    """

    model_config = _alias_config
    key: DataFieldKey
    label: ShortText
    type: DataFieldType = DataFieldType.string
    required: bool = True
    options: list[ShortText] = Field(default=[], max_length=MAX_DATA_FIELD_OPTIONS)
    filled_by: DataFilledBy = DataFilledBy.form

    @model_validator(mode="after")
    def _check_options(self) -> Self:
        """Require distinct options of a ``choice`` field, and none of any other."""
        if self.type is DataFieldType.choice:
            if not self.options:
                raise ValueError(f"field {self.key!r} needs at least one option")
            if len(set(self.options)) != len(self.options):
                raise ValueError(f"field {self.key!r} has duplicate options")
        elif self.options:
            raise ValueError(f"only a choice field has options, not {self.key!r}")
        return self

    @model_validator(mode="after")
    def _check_filled_by(self) -> Self:
        """Tie the ``datetime`` type to the values no person types."""
        is_datetime = self.type is DataFieldType.datetime
        if self.filled_by is DataFilledBy.submission_time and not is_datetime:
            raise ValueError(f"submission time {self.key!r} must be a datetime")
        if self.filled_by is DataFilledBy.form and is_datetime:
            raise ValueError(f"datetime {self.key!r} cannot be entered in a form")
        return self


def is_safe_change(old: Sequence[DataField], new: Sequence[DataField]) -> bool:
    """Whether a schema in use may get other fields.

    The tasks collecting for it name its fields by key, and a form may be open that
    was drawn from the old ones: its answer has to fit the new ones too. So a field
    keeps its key, type and origin and loses no option, and nothing becomes required.
    Labels, the order, new options and new optional fields are free.

    A new yes/no field of a form is not: an open form lacks its box, which would be
    read as a "No" nobody gave.

    Args:
        old: The fields the schema has.
        new: The fields it would get.

    Returns:
        ``True`` when nothing that uses the schema is disturbed.
    """

    def required(field: DataField) -> bool:
        # The server sets a submission time itself, required or not.
        return field.required and field.filled_by is not DataFilledBy.submission_time

    before = {f.key: f for f in old}
    if before.keys() - {f.key for f in new}:
        return False
    for field in new:
        was = before.get(field.key)
        if was is None:
            is_box = (field.type, field.filled_by) == (
                DataFieldType.boolean,
                DataFilledBy.form,
            )
            if required(field) or is_box:
                return False
        elif (
            (field.type, field.filled_by) != (was.type, was.filled_by)
            or (required(field) and not required(was))
            or not set(was.options) <= set(field.options)
        ):
            return False
    return True


class DataSchemaUpdate(SQLModel):
    """Partial update payload for a DataSchema -- every field is optional.

    ``fields`` replaces the whole list.
    """

    model_config = _alias_config
    name: EntityName | None = None
    description: DescText | None = None
    fields: list[DataField] | None = Field(
        default=None, min_length=1, max_length=MAX_DATA_FIELDS
    )

    @field_validator("fields")
    @classmethod
    def _unique_keys(cls, fields: list[DataField] | None) -> list[DataField] | None:
        """Reject two fields with the same key."""
        keys = [f.key for f in fields or []]
        if len(set(keys)) != len(keys):
            raise ValueError("field keys must be unique")
        return fields


class DataSchemaCreate(DataSchemaUpdate):
    """Creation payload for a DataSchema: a name and at least one field."""

    name: EntityName
    fields: list[DataField] = Field(min_length=1, max_length=MAX_DATA_FIELDS)


class DataSchema(TenantScoped, BaseEntity, table=True):
    """Database-persisted DataSchema; ``name`` is unique within a tenant.

    ``field_defs`` holds the fields as plain dicts, since SQLAlchemy's JSON
    serializer cannot encode a Pydantic model; :class:`DataSchemaRead` restores
    them.
    """

    __tablename__ = "data_schemas"
    tenant_id: str = Field(foreign_key="tenants.id", ondelete="RESTRICT")
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_data_schemas_tenant_id_name"),
    )

    name: str
    description: str | None = None
    field_defs: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSONColumn, nullable=False)
    )


class DataSchemaRead(BaseEntity):
    """Read view of a DataSchema returned by the API."""

    model_config = _alias_config
    tenant_id: str
    name: str
    description: str | None = None
    fields: list[DataField] = []

    @classmethod
    def from_schema(cls, schema: DataSchema) -> Self:
        """Build the read view of a persisted schema."""
        return cls.model_validate(
            {**schema.model_dump(exclude={"field_defs"}), "fields": schema.field_defs}
        )
