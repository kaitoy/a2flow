"""Use case service for MCPServer resources.

Wraps the :class:`MCPServerRepository` with the business rules the routers need
(raising :class:`NotFoundError` when a server is missing, and validating the
*merged* per-transport shape — ``MCPServerCreate``'s validator covers POST
bodies, but only the service can see what a PATCH merges into) and hosts the
orchestrations the admin UI needs: connecting to a registered server to list
the tools it advertises, and launching an unsaved script to list or run its
tools before it is saved.
"""

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from mcp import types

from infrastructure import builtin_mcp
from infrastructure.mcp_client import McpConnection
from infrastructure.mcp_connection import resolve_connection
from infrastructure.mcp_executor import get_mcp_executor
from infrastructure.secret_resolver import PLACEHOLDER_PATTERN, SecretResolver
from models.mcp_server import (
    MCPServer,
    MCPServerCreate,
    McpServerRead,
    MCPServerUpdate,
    McpToolInfo,
    McpTransport,
    ScriptCallRequest,
    ScriptCallResult,
    ScriptTestRequest,
    ScriptToolsResult,
    check_script_syntax,
    referenced_env_names,
)
from repositories.exceptions import (
    ForeignKeyViolationError,
    McpConnectionError,
    McpServerValidationError,
    NotFoundError,
)
from repositories.mcp_server import MCPServerRepository
from repositories.query import FilterSpec, SortSpec

# Module-level alias for ``list[McpToolInfo]``. The service defines a method
# named ``list``, which causes mypy to resolve a bare ``list[...]`` annotation
# in methods declared after it to that method rather than the builtin; the
# alias is evaluated in module scope where ``list`` is unambiguously the builtin.
_McpToolInfoList = list[McpToolInfo]

#: Every transport-specific field, mapped to the value that clears it.
_TRANSPORT_FIELDS: dict[str, Any] = {
    "url": None,
    "headers": {},
    "command": None,
    "args": [],
    "env": {},
    "language": None,
    "source": None,
    "packages": [],
}

#: The transport-specific fields each transport may carry.
_TRANSPORT_FIELDS_BY: dict[McpTransport, set[str]] = {
    McpTransport.streamable_http: {"url", "headers"},
    McpTransport.stdio: {"command", "args", "env"},
    McpTransport.script: {"language", "source", "packages", "env"},
}

#: The fields a PATCH switching *to* each transport must supply.
_REQUIRED_BY: dict[McpTransport, tuple[str, ...]] = {
    McpTransport.streamable_http: ("url",),
    McpTransport.stdio: ("command",),
    McpTransport.script: ("language", "source"),
}


#: Alias for ``list[McpServerRead]``: the ``list`` method below shadows the
#: builtin inside the service class body.
_ReadList = list[McpServerRead]


class MCPServerService:
    """Application service orchestrating MCPServer operations."""

    def __init__(
        self,
        repo: MCPServerRepository,
        resolver: SecretResolver,
        tenant_id: str | None = None,
        *,
        secrets_for_tenant: Callable[[str], SecretResolver],
    ) -> None:
        """Initialize the service.

        Args:
            repo: Repository providing MCPServer persistence.
            resolver: Resolver expanding ``${secret:NAME/KEY}`` placeholders in
                header values before connecting to a server.
            tenant_id: The request's tenant. An unsaved script under test is
                launched in this tenant's sandbox, since it has no row to carry
                one.
            secrets_for_tenant: Builds the resolver of one tenant's secrets. A
                registered server's placeholders are resolved in the server's
                own tenant, never the request's: in the all-tenants view the
                request has no tenant, and a name would otherwise match a
                secret of whichever tenant holds one.
        """
        self._repo = repo
        self._resolver = resolver
        self._tenant_id = tenant_id
        self._secrets_for_tenant = secrets_for_tenant

    async def _assert_refs_visible(self, values: Iterable[str]) -> None:
        """Raise unless every secret the values reference is visible to the caller.

        Covers both ``${secret:NAME/KEY}`` and ``${gcp-token:NAME/KEY}``. A
        hidden secret is reported exactly like a missing one, so the check
        cannot be used to learn which hidden names exist.

        Args:
            values: Header or env values, possibly holding placeholders.

        Raises:
            ForeignKeyViolationError: If a referenced secret does not exist or
                is hidden from the caller by an access-control tag.
        """
        for value in values:
            # The pattern and scan resolution uses, so the names checked are
            # exactly the names that will be resolved.
            for match in PLACEHOLDER_PATTERN.finditer(value):
                if not await self._resolver.is_visible(match.group(2)):
                    raise ForeignKeyViolationError("Secret", match.group(2))

    async def get(self, server_id: str) -> MCPServer:
        """Return the MCPServer with the given ID.

        Args:
            server_id: Identifier of the server to fetch.

        Returns:
            The matching MCPServer.

        Raises:
            NotFoundError: If no server exists with the given ID.
        """
        server = await self._repo.get(server_id)
        if server is None:
            raise NotFoundError("MCPServer", server_id)
        return server

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        tag_ids: Sequence[str] = (),
    ) -> list[MCPServer]:
        """Return a page of MCPServer records.

        Args:
            limit: Maximum number of records to return.
            offset: Number of records to skip.
            sort: Ordering instructions applied to the query.
            filters: Field filters applied to the query.
            tag_ids: Narrows the page to servers carrying every listed tag.

        Returns:
            The requested page of servers.
        """
        return await self._repo.list(
            limit=limit, offset=offset, sort=sort, filters=filters, tag_ids=tag_ids
        )

    async def to_read(self, server: MCPServer) -> McpServerRead:
        """Project one MCPServer into its API read view, attaching its tags.

        Args:
            server: The persisted server to project.

        Returns:
            The read view, with tag ids attached.
        """
        return McpServerRead.from_server(
            server, tag_ids=await self._repo.tag_ids_for(server.id)
        )

    async def to_read_many(self, servers: Sequence[MCPServer]) -> _ReadList:
        """Project a page of MCPServers into read views, reading their tags in one query.

        Args:
            servers: The persisted records to project.

        Returns:
            The read views, in the order they were given.
        """
        by_id = await self._repo.tag_ids_for_many([x.id for x in servers])
        return [
            McpServerRead.from_server(x, tag_ids=by_id.get(x.id, [])) for x in servers
        ]

    async def set_tags(self, server_id: str, tag_ids: Sequence[str]) -> MCPServer:
        """Replace a MCPServer's tag attachments wholesale.

        Args:
            server_id: Identifier of the server to retag.
            tag_ids: Ids of the tags it should carry.

        Returns:
            The server, unchanged apart from its attachments.

        Raises:
            NotFoundError: If no server exists with the given ID.
            ForeignKeyViolationError: If any id does not name a tag of this
                tenant.
        """
        return await self._repo.set_tags(server_id, tag_ids)

    async def create(self, data: MCPServerCreate, *, user_id: str) -> MCPServer:
        """Create a new MCPServer.

        Args:
            data: Fields for the new server.
            user_id: ID of the user creating the server.

        Returns:
            The created MCPServer.

        Raises:
            ForeignKeyViolationError: If ``headers`` or ``env`` reference a
                secret that does not exist or is hidden from the caller.
        """
        await self._assert_refs_visible([*data.headers.values(), *data.env.values()])
        return await self._repo.create(data, user_id=user_id)

    async def update(
        self, server_id: str, data: MCPServerUpdate, *, user_id: str
    ) -> MCPServer:
        """Apply a partial update, validating the merged per-transport shape.

        The effective transport is ``data.transport`` when provided, else the
        stored one. Fields explicitly sent in the PATCH must fit the effective
        transport's shape; fields belonging to *another* transport that merely
        remain on the stored record (a transport switch) are cleared
        automatically. For a stdio server, any ``${env:NAME}`` placeholder in
        the effective ``args`` must name a key of the effective ``env``, and a
        Python script server's effective ``source`` must compile — both
        computed the same way as ``effective`` itself, since a PATCH may touch
        only one of the fields involved.

        Args:
            server_id: Identifier of the server to update.
            data: Fields to update.
            user_id: ID of the user performing the update.

        Returns:
            The updated MCPServer.

        Raises:
            NotFoundError: If no server exists with the given ID.
            McpServerValidationError: If the merged result violates the
                effective transport's shape, its ``args`` embed a
                ``${env:NAME}`` placeholder naming a key absent from the
                effective ``env``, or its Python source does not compile; or
                if the server is the built-in one, or the PATCH would make it so.
            ForeignKeyViolationError: If the effective ``headers`` or ``env``
                reference a secret that does not exist or is hidden from the
                caller -- checked against the stored values too, so changing
                only the URL or the code cannot carry a hidden secret somewhere
                new.
        """
        existing = await self.get(server_id)
        _assert_not_builtin(existing)
        if data.transport is McpTransport.builtin:
            raise McpServerValidationError("A server cannot be made builtin")
        effective = data.transport or existing.transport
        foreign = _TRANSPORT_FIELDS.keys() - _TRANSPORT_FIELDS_BY[effective]

        sent_foreign = sorted(f for f in foreign if getattr(data, f))
        if sent_foreign:
            raise McpServerValidationError(
                f"A {effective} server must not set {', '.join(sent_foreign)}"
            )
        updates: dict[str, Any] = {}
        if existing.transport is not effective:
            missing = [f for f in _REQUIRED_BY[effective] if getattr(data, f) is None]
            if missing:
                raise McpServerValidationError(
                    f"Switching to a {effective} server requires "
                    + " and ".join(missing)
                )
            updates = {f: _TRANSPORT_FIELDS[f] for f in foreign}

        if effective is McpTransport.stdio:
            effective_args = data.args if data.args is not None else existing.args
            effective_env = data.env if data.env is not None else existing.env
            missing_env = referenced_env_names(effective_args) - effective_env.keys()
            if missing_env:
                raise McpServerValidationError(
                    "args reference undefined env vars: "
                    + ", ".join(sorted(missing_env))
                )
        elif effective is McpTransport.script:
            language = data.language or existing.language
            source = data.source or existing.source
            if language is not None and source is not None:
                try:
                    check_script_syntax(language, source)
                except ValueError as exc:
                    raise McpServerValidationError(str(exc)) from exc

        if updates:
            data = data.model_copy(update=updates)
        headers = data.headers if data.headers is not None else existing.headers
        env = data.env if data.env is not None else existing.env
        await self._assert_refs_visible([*headers.values(), *env.values()])
        return await self._repo.update(server_id, data, user_id=user_id)

    async def delete(self, server_id: str) -> None:
        """Delete an MCPServer.

        Args:
            server_id: Identifier of the server to delete.

        Raises:
            NotFoundError: If no server exists with the given ID.
            McpServerValidationError: If it is the built-in server.
            ReferencedError: If WorkflowTask tool bindings still reference it.
        """
        _assert_not_builtin(await self.get(server_id))
        await self._repo.delete(server_id)

    async def list_tools(self, server_id: str) -> _McpToolInfoList:
        """Connect to a registered server and return its advertised tools.

        Goes through the same executor as the agent's own listings, so a stdio
        server is launched wherever the deployment launches them -- in the MCP
        proxy container, when one is configured. Nothing about *this* call is
        authorized by a task, so no tool certificate is presented; the backend
        authenticates as itself. The built-in server's tools are answered
        without connecting anywhere.

        Args:
            server_id: Identifier of the registered server to query.

        Returns:
            The tools the server advertises, as :class:`McpToolInfo` records.

        Raises:
            NotFoundError: If no server exists with the given ID.
            McpConnectionError: If the server cannot be reached or launched.
            SecretResolutionError: If a ``${secret:NAME/KEY}`` placeholder in the
                server's headers or environment cannot be resolved.
        """
        server = await self.get(server_id)
        if server.transport is McpTransport.builtin:
            return _tool_infos(builtin_mcp.TOOLS)
        connection = await resolve_connection(
            server, self._secrets_for_tenant(server.tenant_id)
        )
        return _tool_infos(await get_mcp_executor().list_tools(connection))

    async def test_script_tools(self, request: ScriptTestRequest) -> ScriptToolsResult:
        """Launch an unsaved script and return the tools it advertises.

        Args:
            request: The script as the form's editor holds it.

        Returns:
            The tools, or -- when the script cannot be loaded or launched --
            the reason, typically the runner's traceback. It is returned rather
            than hidden like a registered server's failure, since it quotes
            only what the caller wrote.

        Raises:
            SecretResolutionError: If an ``env`` placeholder cannot be resolved.
        """
        connection = await self._script_connection(request)
        try:
            tools = await get_mcp_executor().list_tools(connection)
        except McpConnectionError as exc:
            return ScriptToolsResult(error=_script_error(exc))
        return ScriptToolsResult(tools=_tool_infos(tools))

    async def test_script_call(self, request: ScriptCallRequest) -> ScriptCallResult:
        """Launch an unsaved script and run one of its tools.

        Args:
            request: The script, the tool to run, and its arguments.

        Returns:
            The tool's text output, or its error -- including a load or launch
            failure, reported the same way for the reason given in
            :meth:`test_script_tools`.

        Raises:
            SecretResolutionError: If an ``env`` placeholder cannot be resolved.
        """
        connection = await self._script_connection(request)
        try:
            result = await get_mcp_executor().test_call_tool(
                connection, request.tool_name, request.arguments
            )
        except McpConnectionError as exc:
            return ScriptCallResult(is_error=True, content=[_script_error(exc)])
        return ScriptCallResult(
            is_error=bool(result.is_error),
            content=[
                block.text
                for block in result.content
                if isinstance(block, types.TextContent)
            ],
            structured=result.structured_content,
        )

    async def _script_connection(self, request: ScriptTestRequest) -> McpConnection:
        """Resolve an unsaved script into the connection that launches its runner.

        Builds a transient, never-persisted :class:`MCPServer` so the script is
        launched exactly as it will be once saved. Its tenant is the caller's,
        which picks the sandbox it runs in; it has no audit fields, which only a
        stored row needs.

        Args:
            request: The script to launch.

        Returns:
            The runner's connection, with ``env`` secrets resolved.

        Raises:
            ForeignKeyViolationError: If ``env`` references a secret that does
                not exist or is hidden from the caller -- the call's result
                goes straight back to them, value included.
        """
        await self._assert_refs_visible(request.env.values())
        server = MCPServer(  # type: ignore[call-arg]
            name="script-test",
            transport=McpTransport.script,
            language=request.language,
            source=request.source,
            packages=request.packages,
            env=request.env,
            tenant_id=self._tenant_id,  # type: ignore[arg-type]  # transient row
        )
        return await resolve_connection(server, self._resolver)


def _assert_not_builtin(server: MCPServer) -> None:
    """Refuse to change or delete the built-in server, which A2Flow manages.

    Args:
        server: The stored server about to be changed.

    Raises:
        McpServerValidationError: If it is the built-in server.
    """
    if server.transport is McpTransport.builtin:
        raise McpServerValidationError(
            "The built-in server cannot be changed or deleted"
        )


def _script_error(exc: McpConnectionError) -> str:
    """Return a script test's failure reason without the transport's type label.

    A load failure arrives as the runner's JSON-RPC error, which the client
    reports as ``MCPError: <traceback>``; the label says nothing to the
    script's author and misaligns the traceback's first line.

    Args:
        exc: The failure to describe.

    Returns:
        The reason, minus a leading ``MCPError: ``.
    """
    return exc.reason.removeprefix("MCPError: ")


def _tool_infos(tools: Sequence[types.Tool]) -> _McpToolInfoList:
    """Project MCP tool records into the API's :class:`McpToolInfo` shape.

    Args:
        tools: The tools a server advertised.

    Returns:
        One :class:`McpToolInfo` per tool, in order.
    """
    return [
        McpToolInfo(
            name=tool.name,
            description=tool.description,
            input_schema=tool.input_schema,
            output_schema=tool.output_schema,
        )
        for tool in tools
    ]
