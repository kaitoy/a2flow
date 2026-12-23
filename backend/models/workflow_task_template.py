"""WorkflowTaskTemplate data models for create, update, read, and persistence.

A WorkflowTaskTemplate is one step of a Workflow's pre-designed task list. The
templates are produced by the workflow's design session (the agent registers
them via the design tools) and may also be edited manually through the admin
API. When the workflow is executed, its templates are copied into status-ful
:class:`models.workflow_task.WorkflowTask` rows belonging to the new
WorkflowExecution, so later template edits never affect runs already started.

Like session tasks, templates form a directed acyclic graph (DAG): dependency
edges live in :class:`WorkflowTaskTemplateDependency` and are surfaced on read
models as ``depends_on_ids``. Templates are listed in ``created_at`` order;
there is no separate layout/ordering field. MCP tool bindings live in
:class:`WorkflowTaskTemplateToolBinding` and are surfaced as ``tool_bindings``;
they are copied onto the run's tasks at execute time, ``requires_input_approval``
included. Templates carry no
``status`` — status is a property of a run, not of the design.
"""

from pydantic.alias_generators import to_camel
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.base import BaseEntity, JSONColumn
from models.constraints import DescText, ShortText
from models.data_schema import MAX_DATA_FIELDS, DataFieldKey
from models.tenant_scoped import TenantScoped
from models.workflow_task import ToolBinding

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)


class WorkflowTaskTemplateUpdate(SQLModel):
    """Partial update payload for a WorkflowTaskTemplate — every field is optional.

    Does not include ``workflow_id``: templates cannot be re-parented to a
    different workflow after creation. When ``depends_on_ids`` is ``None`` the
    template's dependency edges are left unchanged; when it is an explicit list
    the full set of edges is replaced with that list. ``tool_bindings`` follows
    the same semantics for the template's bound MCP tools.

    ``data_schema_id`` names the :class:`models.data_schema.DataSchema` the task
    collects data for, and ``data_field_keys`` which of its fields; empty means
    every field. Setting the schema without the fields resets those.
    """

    model_config = _alias_config
    title: ShortText | None = None
    description: DescText | None = None
    depends_on_ids: list[str] | None = None
    tool_bindings: list[ToolBinding] | None = None
    data_schema_id: str | None = None
    data_field_keys: list[DataFieldKey] | None = Field(
        default=None, max_length=MAX_DATA_FIELDS
    )


class WorkflowTaskTemplateCreate(WorkflowTaskTemplateUpdate):
    """Creation payload for a WorkflowTaskTemplate.

    Inherits the optional fields from :class:`WorkflowTaskTemplateUpdate`,
    tightens ``title`` to required, adds the required parent ``workflow_id``
    foreign key, and defaults ``depends_on_ids`` and ``tool_bindings`` to
    empty lists.
    """

    workflow_id: str
    title: ShortText
    depends_on_ids: list[str] = []
    tool_bindings: list[ToolBinding] = []
    data_field_keys: list[DataFieldKey] = Field(default=[], max_length=MAX_DATA_FIELDS)


class WorkflowTaskTemplate(TenantScoped, BaseEntity, table=True):
    """Database-persisted WorkflowTaskTemplate record belonging to a Workflow.

    This table holds only the scalar fields of a template. Dependency edges
    live in :class:`WorkflowTaskTemplateDependency`; they are not columns here.
    """

    __tablename__ = "workflow_task_templates"
    __table_args__ = (
        Index("ix_workflow_task_templates_workflow_id", "workflow_id"),
        Index("ix_workflow_task_templates_data_schema_id", "data_schema_id"),
        ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["data_schema_id"],
            ["data_schemas.id"],
            ondelete="RESTRICT",
            name="fk_workflow_task_templates_data_schema_id",
        ),
    )

    workflow_id: str
    title: str
    description: str | None = None
    data_schema_id: str | None = None
    data_field_keys: list[str] = Field(
        default_factory=list, sa_column=Column(JSONColumn, nullable=False)
    )


class WorkflowTaskTemplateRead(BaseEntity):
    """Read model returned by the API, including resolved dependency edges.

    Mirrors the persisted scalar fields of :class:`WorkflowTaskTemplate` and
    adds ``depends_on_ids``, the list of template IDs this template depends on,
    and ``tool_bindings``, the MCP tools bound to this template.
    """

    workflow_id: str
    title: str
    description: str | None = None
    depends_on_ids: list[str] = []
    tool_bindings: list[ToolBinding] = []
    data_schema_id: str | None = None
    data_field_keys: list[str] = []


class WorkflowTaskTemplateDependency(SQLModel, table=True):
    """Directed dependency edge between two WorkflowTaskTemplates of a workflow.

    A row ``(template_id=T, depends_on_id=D)`` means template ``T`` depends on
    template ``D`` — that is, ``D`` must precede ``T``. Edges are required to
    form a DAG; cycles are rejected by the repository before insertion. Both
    endpoints cascade-delete with their templates, and a check constraint
    forbids self-loops.
    """

    __tablename__ = "workflow_task_template_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["template_id"],
            ["workflow_task_templates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["depends_on_id"],
            ["workflow_task_templates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "template_id <> depends_on_id",
            name="ck_workflow_task_template_dependency_no_self_loop",
        ),
        Index("ix_workflow_task_template_dependencies_depends_on_id", "depends_on_id"),
    )

    template_id: str = Field(primary_key=True)
    depends_on_id: str = Field(primary_key=True)


class WorkflowTaskTemplateToolBinding(SQLModel, table=True):
    """Join row binding one MCP tool to a WorkflowTaskTemplate.

    A row ``(template_id=T, mcp_server_id=S, tool_name=N)`` means the task
    copied from template ``T`` may invoke tool ``N`` on registered server ``S``
    while it is in progress. Bindings cascade-delete with their template; the
    server side is ``RESTRICT`` so a registered server cannot be deleted while
    templates still bind its tools.

    ``requires_input_approval``, ``elicits`` and ``callable_from_forms`` are
    copied onto the run's task alongside the pair they qualify. This is the only
    place they can be set -- a run cannot -- which is what makes them properties
    of the *design*. See
    :class:`models.workflow_task.ToolBinding`.
    """

    __tablename__ = "workflow_task_template_tool_bindings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["template_id"],
            ["workflow_task_templates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["mcp_server_id"],
            ["mcp_servers.id"],
            ondelete="RESTRICT",
        ),
        Index("ix_workflow_task_template_tool_bindings_mcp_server_id", "mcp_server_id"),
    )

    template_id: str = Field(primary_key=True)
    mcp_server_id: str = Field(primary_key=True)
    tool_name: str = Field(primary_key=True)
    requires_input_approval: bool = Field(default=True)
    elicits: bool = Field(default=False)
    callable_from_forms: bool = Field(default=False)
