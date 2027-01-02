"""WorkflowTaskTemplate repository: Protocol interface and SQLModel-backed implementation.

Templates form a directed acyclic graph (DAG): each template may depend on zero
or more other templates of the same workflow. Dependency edges are persisted in
the ``workflow_task_template_dependencies`` join table and exposed on
:class:`WorkflowTaskTemplateRead` as ``depends_on_ids``. The repository enforces
the same invariants as the session-task repository whenever edges are written:
every dependency target must exist and belong to the same workflow, a template
may not depend on itself, and the resulting edge set must remain acyclic. Writes
that could close a cycle hold a per-workflow lock from that check to the commit.

Templates may additionally bind MCP tools (a registered server plus a tool
name). Bindings are persisted in the ``workflow_task_template_tool_bindings``
join table and exposed on :class:`WorkflowTaskTemplateRead` as
``tool_bindings``; every newly bound server must be visible to the caller (the
MCPServer repository applies their access-control tags) when bindings are
written.
"""

from collections.abc import Collection, Iterable, Sequence
from typing import Protocol

from sqlalchemy import ColumnElement
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.locks import advisory_lock, workflow_edges_key
from models.tag import WorkflowTag
from models.workflow_published_version import WorkflowPublishedVersionTemplate
from models.workflow_task import ToolBinding
from models.workflow_task_template import (
    WorkflowTaskTemplate,
    WorkflowTaskTemplateCreate,
    WorkflowTaskTemplateDependency,
    WorkflowTaskTemplateRead,
    WorkflowTaskTemplateToolBinding,
    WorkflowTaskTemplateUpdate,
)
from repositories._integrity import commit_or_translate_user_fk
from repositories._scoped import TenantScopedRepository
from repositories.data_schema import SqlDataSchemaRepository
from repositories.exceptions import (
    DependencyCycleError,
    ForeignKeyViolationError,
    NotFoundError,
)
from repositories.mcp_server import MCPServerRepository
from repositories.query import FilterSpec, SortSpec, apply_filters, apply_sort
from repositories.tags import TagLinks
from repositories.workflow import WorkflowRepository
from repositories.workflow_task import _dedupe, _dedupe_bindings, _sorted_bindings

# Module-level aliases for ``list[...]`` types. The repository defines a method
# named ``list``, which causes mypy to resolve a bare ``list[...]`` annotation in
# methods declared after it to that method rather than the builtin; the aliases
# are evaluated in module scope where ``list`` is unambiguously the builtin.
_StrList = list[str]
_BindingList = list[ToolBinding]

MAX_TASK_TEMPLATES = 1000
"""Page size used when a caller needs a workflow's *whole* set of task templates in one read.

Publishing and executing both work on the complete template list rather than a
page of it. This matches the maximum ``limit`` the list endpoints accept, so no
template list that the API can produce is silently truncated here.
"""


class WorkflowTaskTemplateRepository(Protocol):
    """Interface for WorkflowTaskTemplate persistence operations."""

    async def get(self, template_id: str) -> WorkflowTaskTemplateRead | None: ...

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        workflow_id: str | None = None,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[WorkflowTaskTemplateRead]: ...

    async def create(
        self, data: WorkflowTaskTemplateCreate, *, user_id: str
    ) -> WorkflowTaskTemplateRead: ...

    async def update(
        self, template_id: str, data: WorkflowTaskTemplateUpdate, *, user_id: str
    ) -> WorkflowTaskTemplateRead: ...

    async def delete(self, template_id: str) -> None: ...

    async def replace_all_for_workflow(
        self,
        workflow_id: str,
        templates: Sequence[WorkflowPublishedVersionTemplate],
        *,
        user_id: str,
    ) -> None: ...


class SqlWorkflowTaskTemplateRepository(TenantScopedRepository[WorkflowTaskTemplate]):
    """SQLModel-backed implementation of WorkflowTaskTemplateRepository.

    Validates that the referenced ``workflow_id`` exists before creating a
    template, raising ForeignKeyViolationError if it does not. Dependency edges
    are validated for existence, same-workflow membership, self-loops, and
    acyclicity before being written; reads resolve a template's outgoing edges
    into ``depends_on_ids``. Tool bindings are validated against the registered
    MCP servers before being written; reads resolve them into ``tool_bindings``.
    """

    model = WorkflowTaskTemplate

    def __init__(
        self,
        session: AsyncSession,
        workflows: WorkflowRepository,
        mcp_repo: MCPServerRepository,
        *,
        tenant_id: str | None,
        access_tag_ids: frozenset[str] | None = None,
    ) -> None:
        """Store the session and the Workflow/MCPServer repos for FK checks.

        Args:
            session: The async session to query with.
            workflows: Validates the parent workflow on create.
            mcp_repo: Validates newly bound MCP servers.
            tenant_id: The tenant every query is scoped to.
            access_tag_ids: Ids of the tags the caller holds through their
                groups, for access control -- see
                :class:`repositories.tags.TagLinks`. A template has no tags of
                its own; it is gated by its workflow's
                :class:`models.tag.WorkflowTag` rows -- see
                :meth:`_visibility_clause`. ``None`` (background jobs, agent
                tools) is unrestricted.
        """
        super().__init__(session, tenant_id=tenant_id)
        self._workflows = workflows
        self._mcp = mcp_repo
        self._schemas = SqlDataSchemaRepository(session, tenant_id=tenant_id)
        self._tags = TagLinks(
            session, WorkflowTag, tenant_id=tenant_id, access_tag_ids=access_tag_ids
        )

    def _visibility_clause(self) -> ColumnElement[bool] | None:
        """Hide templates whose workflow is gated by a tag the caller does not hold.

        Correlates through ``workflow_id``, as the approval repository does
        through its execution: the tags live on the workflow. Without it a
        template id learned before the workflow was tagged would still read,
        update and delete the step.
        """
        return self._tags.visibility_clause(col(WorkflowTaskTemplate.workflow_id))

    async def get(self, template_id: str) -> WorkflowTaskTemplateRead | None:
        """Return the template with the given ID resolved into a read model, or ``None``."""
        template = await self._get_scoped(template_id)
        if template is None:
            return None
        return self._to_read(
            template,
            await self._deps_for(template_id),
            await self._bindings_for(template_id),
        )

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        workflow_id: str | None = None,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
    ) -> list[WorkflowTaskTemplateRead]:
        """Return templates, defaulting to ``created_at`` (then ``id``) order.

        When ``workflow_id`` is supplied, only templates belonging to that
        workflow are returned. Each template's outgoing dependency edges are
        resolved into ``depends_on_ids`` with a single batched query.
        """
        stmt = select(WorkflowTaskTemplate)
        stmt = self._scoped(stmt)
        if workflow_id is not None:
            stmt = stmt.where(WorkflowTaskTemplate.workflow_id == workflow_id)
        stmt = apply_filters(
            stmt, WorkflowTaskTemplate, filters, readable=WorkflowTaskTemplateRead
        )
        stmt = apply_sort(
            stmt,
            WorkflowTaskTemplate,
            sort,
            default=[
                col(WorkflowTaskTemplate.created_at).asc(),
                col(WorkflowTaskTemplate.id).asc(),
            ],
            readable=WorkflowTaskTemplateRead,
        )
        result = await self._db.exec(stmt.limit(limit).offset(offset))
        templates = list(result.all())
        deps = await self._deps_for_many([t.id for t in templates])
        bindings = await self._bindings_for_many([t.id for t in templates])
        return [
            self._to_read(t, deps.get(t.id, []), bindings.get(t.id, []))
            for t in templates
        ]

    async def create(
        self, data: WorkflowTaskTemplateCreate, *, user_id: str
    ) -> WorkflowTaskTemplateRead:
        """Create a new template after validating the parent workflow, dependencies, and tool bindings."""
        tenant_id = self._require_tenant()
        if await self._workflows.get(data.workflow_id) is None:
            raise ForeignKeyViolationError("Workflow", data.workflow_id)
        template = WorkflowTaskTemplate.model_validate(
            {
                **data.model_dump(exclude={"depends_on_ids", "tool_bindings"}),
                "tenant_id": tenant_id,
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        dep_ids = _dedupe(data.depends_on_ids or [])
        await self._validate_dependencies(template.id, data.workflow_id, dep_ids)
        bindings = _dedupe_bindings(data.tool_bindings or [])
        await self._validate_bindings(bindings)
        await self._settle_data_fields(template)
        self._db.add(template)
        for dep_id in dep_ids:
            self._db.add(
                WorkflowTaskTemplateDependency(
                    template_id=template.id, depends_on_id=dep_id
                )
            )
        for binding in bindings:
            self._db.add(
                WorkflowTaskTemplateToolBinding(
                    template_id=template.id, **binding.model_dump()
                )
            )
        await commit_or_translate_user_fk(self._db, user_id=user_id)
        await self._db.refresh(template)
        return self._to_read(template, sorted(dep_ids), _sorted_bindings(bindings))

    async def update(
        self, template_id: str, data: WorkflowTaskTemplateUpdate, *, user_id: str
    ) -> WorkflowTaskTemplateRead:
        """Apply a partial update to an existing template.

        When ``data.depends_on_ids`` is ``None`` the template's edges are left
        unchanged; when it is a list the full set of outgoing edges is replaced
        after validation. ``data.tool_bindings`` follows the same semantics for
        the template's bound MCP tools. ``workflow_id`` is not part of
        ``WorkflowTaskTemplateUpdate`` so no parent re-validation is needed here.
        """
        self._require_tenant()
        template = await self._get_scoped(template_id)
        if template is None:
            raise NotFoundError("WorkflowTaskTemplate", template_id)
        if not data.depends_on_ids:
            return await self._apply_update(template, data, user_id=user_id)
        # Taken before anything is written: on SQLite a pending write would hold
        # the database against whoever has the lock. ``create`` needs no lock, as
        # nothing can depend on a template that does not exist yet.
        async with advisory_lock(workflow_edges_key(template.workflow_id)):
            return await self._apply_update(template, data, user_id=user_id)

    async def _apply_update(
        self,
        template: WorkflowTaskTemplate,
        data: WorkflowTaskTemplateUpdate,
        *,
        user_id: str,
    ) -> WorkflowTaskTemplateRead:
        """Write a partial update and commit it. See :meth:`update`."""
        template_id = template.id
        template.sqlmodel_update(
            data.model_dump(
                exclude_unset=True, exclude={"depends_on_ids", "tool_bindings"}
            )
        )
        if data.model_fields_set & {"data_schema_id", "data_field_keys"}:
            if "data_field_keys" not in data.model_fields_set:
                template.data_field_keys = []
            await self._settle_data_fields(template)
        template.updated_by = user_id
        self._db.add(template)
        if data.depends_on_ids is not None:
            dep_ids = _dedupe(data.depends_on_ids)
            await self._validate_dependencies(
                template_id, template.workflow_id, dep_ids
            )
            await self._replace_edges(template_id, dep_ids)
        if data.tool_bindings is not None:
            bindings = _dedupe_bindings(data.tool_bindings)
            current = await self._bindings_for(template_id)
            await self._validate_bindings(bindings, {b.mcp_server_id for b in current})
            await self._replace_bindings(template_id, bindings)
        await commit_or_translate_user_fk(self._db, user_id=user_id)
        await self._db.refresh(template)
        return self._to_read(
            template,
            await self._deps_for(template_id),
            await self._bindings_for(template_id),
        )

    async def delete(self, template_id: str) -> None:
        """Delete the template with the given ID, raising NotFoundError if missing.

        Dependency edges referencing the template (in either direction) are
        removed by the ``ON DELETE CASCADE`` foreign keys on
        ``workflow_task_template_dependencies``.
        """
        self._require_tenant()
        template = await self._get_scoped(template_id)
        if template is None:
            raise NotFoundError("WorkflowTaskTemplate", template_id)
        await self._db.delete(template)
        await self._db.commit()

    async def replace_all_for_workflow(
        self,
        workflow_id: str,
        templates: Sequence[WorkflowPublishedVersionTemplate],
        *,
        user_id: str,
    ) -> None:
        """Replace a workflow's whole template set with the given snapshot.

        Used by ``POST /workflows/{id}/discard-changes`` to restore the task templates
        captured at publish time. Every current template of the workflow is
        deleted (edges and bindings cascade) and the snapshot is re-inserted
        keeping each template's **original ID**, so the recorded
        ``depends_on_ids`` stay valid without remapping.

        Dependency edges are not re-validated: the snapshot was a valid DAG of
        this workflow when it was captured, and it is written back whole, under
        the lock that keeps a concurrent :meth:`update` from adding to it.
        Tool bindings *are* re-validated, since a bound MCP server may have
        been deleted in the meantime -- for existence only: the snapshot is a
        design already published, so a server hidden from the caller by an
        access-control tag does not block restoring it.

        Args:
            workflow_id: Identifier of the workflow whose templates to replace.
            templates: The snapshot templates to restore.
            user_id: ID of the user performing the restore.

        Raises:
            ForeignKeyViolationError: If a snapshot binding references an MCP
                server that no longer exists, or a template a data schema or a
                field of one that no longer does.
        """
        tenant_id = self._require_tenant()
        bindings_by_template = {
            t.id: _dedupe_bindings(t.tool_bindings) for t in templates
        }
        for server_id in _dedupe(
            b.mcp_server_id for bs in bindings_by_template.values() for b in bs
        ):
            if not await self._mcp.exists(server_id):
                raise ForeignKeyViolationError("MCPServer", server_id)

        for template in templates:
            if template.data_schema_id is not None:
                await self._validate_data_fields(
                    template.data_schema_id, template.data_field_keys
                )

        async with advisory_lock(workflow_edges_key(workflow_id)):
            existing = await self._db.exec(
                select(WorkflowTaskTemplate).where(
                    WorkflowTaskTemplate.tenant_id == tenant_id,
                    WorkflowTaskTemplate.workflow_id == workflow_id,
                )
            )
            for row in existing.all():
                await self._db.delete(row)
            # Flush the deletions before re-inserting: the restored rows reuse the
            # snapshot's primary keys, which would collide with the rows still
            # pending removal in the session.
            await self._db.flush()

            for snapshot in templates:
                self._db.add(
                    WorkflowTaskTemplate(
                        id=snapshot.id,
                        workflow_id=workflow_id,
                        title=snapshot.title,
                        description=snapshot.description,
                        data_schema_id=snapshot.data_schema_id,
                        data_field_keys=list(snapshot.data_field_keys),
                        tenant_id=tenant_id,
                        created_by=user_id,
                        updated_by=user_id,
                    )
                )
            await self._db.flush()
            for snapshot in templates:
                for dep_id in _dedupe(snapshot.depends_on_ids):
                    self._db.add(
                        WorkflowTaskTemplateDependency(
                            template_id=snapshot.id, depends_on_id=dep_id
                        )
                    )
                for binding in bindings_by_template[snapshot.id]:
                    self._db.add(
                        WorkflowTaskTemplateToolBinding(
                            template_id=snapshot.id, **binding.model_dump()
                        )
                    )
            await commit_or_translate_user_fk(self._db, user_id=user_id)

    # -- data-schema helpers -------------------------------------------------

    async def _settle_data_fields(self, template: WorkflowTaskTemplate) -> None:
        """Check what data a template collects, before it is written.

        A template without a schema collects no fields.

        Args:
            template: The template as it is about to be written.

        Raises:
            ForeignKeyViolationError: If the schema does not exist in the
                tenant, or has no field by one of the named keys.
        """
        keys = _dedupe(template.data_field_keys or [])
        if template.data_schema_id is None:
            template.data_field_keys = []
            return
        # An update has already changed the template, which is not checked yet.
        with self._db.no_autoflush:
            await self._validate_data_fields(template.data_schema_id, keys)
        template.data_field_keys = keys

    async def _validate_data_fields(self, schema_id: str, keys: Iterable[str]) -> None:
        """Reject a schema that does not exist in the tenant, or fields it lacks.

        Args:
            schema_id: The schema a template collects for.
            keys: The fields it names.

        Raises:
            ForeignKeyViolationError: If the schema or one of the fields is missing.
        """
        schema = await self._schemas.get(schema_id)
        if schema is None:
            raise ForeignKeyViolationError("DataSchema", schema_id)
        known = {f.key for f in schema.fields}
        for key in keys:
            if key not in known:
                raise ForeignKeyViolationError("DataField", key)

    # -- tool-binding helpers ------------------------------------------------

    async def _bindings_for(self, template_id: str) -> _BindingList:
        """Return the sorted tool bindings of ``template_id``."""
        stmt = select(WorkflowTaskTemplateToolBinding).where(
            WorkflowTaskTemplateToolBinding.template_id == template_id
        )
        result = await self._db.exec(stmt)
        return _sorted_bindings(
            [
                ToolBinding.model_validate(row, from_attributes=True)
                for row in result.all()
            ]
        )

    async def _bindings_for_many(
        self, template_ids: Sequence[str]
    ) -> dict[str, _BindingList]:
        """Return a mapping of template ID to its sorted tool bindings for many templates."""
        out: dict[str, _BindingList] = {tid: [] for tid in template_ids}
        if not template_ids:
            return out
        stmt = select(WorkflowTaskTemplateToolBinding).where(
            col(WorkflowTaskTemplateToolBinding.template_id).in_(template_ids)
        )
        result = await self._db.exec(stmt)
        for row in result.all():
            out.setdefault(row.template_id, []).append(
                ToolBinding.model_validate(row, from_attributes=True)
            )
        return {tid: _sorted_bindings(bindings) for tid, bindings in out.items()}

    async def _replace_bindings(self, template_id: str, bindings: _BindingList) -> None:
        """Delete all tool bindings of ``template_id`` and insert ``bindings`` afresh."""
        existing = await self._db.exec(
            select(WorkflowTaskTemplateToolBinding).where(
                WorkflowTaskTemplateToolBinding.template_id == template_id
            )
        )
        for row in existing.all():
            await self._db.delete(row)
        for binding in bindings:
            self._db.add(
                WorkflowTaskTemplateToolBinding(
                    template_id=template_id, **binding.model_dump()
                )
            )

    async def _validate_bindings(
        self, bindings: _BindingList, already_bound: Collection[str] = ()
    ) -> None:
        """Reject bindings to an MCP server the caller may not see.

        Checked with ``get`` rather than ``exists``: ``get`` honours the
        access-control tags the MCPServer repository was built with, so a
        developer in the template editor or the design agent acting for a user
        binds only the servers that user could open. A hidden server reports
        exactly like a missing one, so its existence is not disclosed. A repo
        built without ``access_tag_ids`` (background jobs) sees every server.

        Args:
            bindings: The proposed tool bindings (deduplicated).
            already_bound: Server ids the template being updated already binds.
                Exempt, so writing back bindings someone else added to a server
                the caller cannot see does not fail.

        Raises:
            ForeignKeyViolationError: If a binding's ``mcp_server_id`` does not
                reference an MCP server visible to the caller.
        """
        for server_id in _dedupe(b.mcp_server_id for b in bindings):
            if server_id in already_bound:
                continue
            if await self._mcp.get(server_id) is None:
                raise ForeignKeyViolationError("MCPServer", server_id)

    # -- dependency helpers ------------------------------------------------

    async def _deps_for(self, template_id: str) -> _StrList:
        """Return the sorted IDs of the templates that ``template_id`` depends on."""
        stmt = select(WorkflowTaskTemplateDependency.depends_on_id).where(
            WorkflowTaskTemplateDependency.template_id == template_id
        )
        result = await self._db.exec(stmt)
        return sorted(result.all())

    async def _deps_for_many(self, template_ids: Sequence[str]) -> dict[str, _StrList]:
        """Return a mapping of template ID to its sorted dependency IDs for many templates."""
        out: dict[str, _StrList] = {tid: [] for tid in template_ids}
        if not template_ids:
            return out
        stmt = select(WorkflowTaskTemplateDependency).where(
            col(WorkflowTaskTemplateDependency.template_id).in_(template_ids)
        )
        result = await self._db.exec(stmt)
        for edge in result.all():
            out.setdefault(edge.template_id, []).append(edge.depends_on_id)
        for ids in out.values():
            ids.sort()
        return out

    async def _replace_edges(self, template_id: str, dep_ids: Sequence[str]) -> None:
        """Delete all outgoing edges of ``template_id`` and insert ``dep_ids`` afresh."""
        existing = await self._db.exec(
            select(WorkflowTaskTemplateDependency).where(
                WorkflowTaskTemplateDependency.template_id == template_id
            )
        )
        for edge in existing.all():
            await self._db.delete(edge)
        for dep_id in dep_ids:
            self._db.add(
                WorkflowTaskTemplateDependency(
                    template_id=template_id, depends_on_id=dep_id
                )
            )

    async def _validate_dependencies(
        self, template_id: str, workflow_id: str, dep_ids: Sequence[str]
    ) -> None:
        """Reject self-loops, missing/cross-workflow targets, and cycles.

        Args:
            template_id: The template whose outgoing edges are being written.
            workflow_id: The workflow ``template_id`` belongs to; every target
                must belong to the same workflow.
            dep_ids: The proposed dependency target IDs (deduplicated).

        Raises:
            DependencyCycleError: If a target is the template itself or if any
                target transitively depends on ``template_id`` (which would
                close a cycle).
            ForeignKeyViolationError: If a target does not exist or belongs to a
                different workflow.
        """
        if not dep_ids:
            return
        for dep_id in dep_ids:
            if dep_id == template_id:
                raise DependencyCycleError(template_id, dep_id)
            dep = await self._get_scoped(dep_id)
            if dep is None or dep.workflow_id != workflow_id:
                raise ForeignKeyViolationError("WorkflowTaskTemplate", dep_id)
        adjacency = await self._workflow_adjacency(workflow_id)
        for dep_id in dep_ids:
            if self._reaches(adjacency, dep_id, template_id):
                raise DependencyCycleError(template_id, dep_id)

    async def _workflow_adjacency(self, workflow_id: str) -> dict[str, set[str]]:
        """Build the dependency adjacency map (template ID -> its dependency IDs) for a workflow."""
        stmt = (
            select(WorkflowTaskTemplateDependency)
            .join(
                WorkflowTaskTemplate,
                col(WorkflowTaskTemplateDependency.template_id)
                == col(WorkflowTaskTemplate.id),
            )
            .where(WorkflowTaskTemplate.workflow_id == workflow_id)
        )
        result = await self._db.exec(stmt)
        adjacency: dict[str, set[str]] = {}
        for edge in result.all():
            adjacency.setdefault(edge.template_id, set()).add(edge.depends_on_id)
        return adjacency

    @staticmethod
    def _reaches(adjacency: dict[str, set[str]], start: str, target: str) -> bool:
        """Return ``True`` if ``target`` is reachable from ``start`` following dependency edges."""
        stack = list(adjacency.get(start, ()))
        seen: set[str] = set()
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(adjacency.get(node, ()))
        return False

    @staticmethod
    def _to_read(
        template: WorkflowTaskTemplate, dep_ids: _StrList, bindings: _BindingList
    ) -> WorkflowTaskTemplateRead:
        """Combine a persisted template with its resolved dependencies and tool bindings."""
        return WorkflowTaskTemplateRead.model_validate(
            {
                **template.model_dump(),
                "depends_on_ids": dep_ids,
                "tool_bindings": bindings,
            }
        )
