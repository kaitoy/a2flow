"""A2Flow's own gateway to the MCP servers a tenant has registered.

Every call the agent makes to a user-registered MCP server passes through
:class:`McpGateway`. The gateway owns the four things the ADK tool functions in
:mod:`infrastructure.mcp_tools` used to each own a copy of:

1. **Authentication** -- turning the caller's claimed :class:`McpPrincipal`
   into a verified :class:`McpIdentity` (which tenant, which run), by
   :class:`AgentRunAuthenticator`.
2. **Authorization** -- a chain of :class:`McpPolicy` objects consulted before
   every operation, each of which may veto by raising
   :class:`McpPolicyDeniedError`.
3. **Stubbing** -- a draft run may answer a call from a recorded tool mock
   instead of reaching the server, through the :class:`McpToolStub` protocol.
   Deliberately *behind* the policy chain, so a stubbed run rehearses the same
   authorization a real one faces.
4. **Credential injection** -- expanding the registered server's
   ``${secret:NAME/KEY}`` placeholders into a connection spec, through
   :func:`infrastructure.mcp_connection.resolve_connection`.

**Deciding is all it does.** *Whether* a call may happen is settled here;
*where* it happens is settled by :mod:`infrastructure.mcp_executor` -- in this
process, or in the MCP proxy container, depending on ``MCP_PROXY_URL``. The
gateway hands over a connection whose secrets are already resolved and the
credential the caller presented, and never opens a connection itself. The one
exception is the built-in server (:mod:`infrastructure.builtin_mcp`), whose
tools are A2Flow's own code needing the database: the gateway answers those
itself, after the same authentication, policy chain, stubbing and audit.

That split is what lets a registered MCP server -- third-party code, launched
as a child process or reached over the network -- run somewhere that holds
neither the database credentials nor the secret encryption key, while every
rule about what it may be asked to do stays here, next to the database that
answers those questions.

Why a layer at all: the hooks above are the seams a real security layer lands
in later. Today the authenticator is a pass-through (the caller is a run this
very process is driving, so there is no channel to forge a session id over).

**Plainly serializable.** Every value this module's public surface accepts or
returns is a plain value object or an MCP wire type -- no ``ToolContext``, no
``AsyncSession``, no ORM row. That is what let the executor seam be added
without reshaping anything, and it is what a future move of the gateway itself
behind an endpoint would rest on. That move is also when
:class:`McpGatewayError` would become an ``HttpMappedError``
(``McpPolicyDeniedError`` -> 403, ``McpServerUnknownError`` -> 404, the rest ->
502).

Note for tests: :func:`get_mcp_gateway` is ``lru_cache``d, so a test that needs a
different policy chain must construct :class:`McpGateway` directly or call
``get_mcp_gateway.cache_clear()``.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from functools import lru_cache
from typing import Any, Protocol

from mcp import types
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure import builtin_mcp, database
from infrastructure.mcp_ca import (
    McpCaError,
    certificate_from_pem,
    load_or_create_root_ca,
)
from infrastructure.mcp_certificate import (
    CertificateVerificationError,
    McpClientCredential,
    VerifiedCredential,
    extract_claims,
    verify_certificate,
)
from infrastructure.mcp_client import ElicitHandler, McpConnection
from infrastructure.mcp_connection import resolve_connection
from infrastructure.mcp_executor import McpExecutor, get_mcp_executor
from infrastructure.secret_resolver import SecretResolver, tenant_secret_resolver
from models.mcp_server import MCPServer, McpTransport
from models.mcp_tool_invocation import McpAuditDecision
from repositories.effective_roles import SqlEffectiveRoleRepository
from repositories.exceptions import McpConnectionError, SecretResolutionError
from repositories.mcp_ca import SqlMcpCertificateAuthorityRepository
from repositories.mcp_server import SqlMCPServerRepository
from repositories.tenant_bootstrap import (
    resolve_agent_run_tenant,
    resolve_workflow_execution_tenant,
)

logger = logging.getLogger(__name__)

#: Message returned when ``call_tool``'s caller maps to no WorkflowExecution.
NO_SESSION = "no workflow execution is bound to the current run; cannot use MCP tools"

#: Message returned when ``list_tools``'s caller maps to no tenant at all.
NO_TENANT = (
    "the current run is not bound to a workflow or design session; "
    "cannot list MCP tools"
)

#: Upper bound on how many registered servers one listing queries.
_MAX_SERVERS = 1000


class PrincipalKind(StrEnum):
    """How the caller identified itself to the gateway."""

    agent_run = "agent_run"
    """The agent, during a turn."""

    form = "form"
    """A form the agent drew, while a person fills it in."""


class McpOperation(StrEnum):
    """Which proxied MCP operation a policy is being consulted about."""

    list_tools = "list_tools"
    call_tool = "call_tool"


@dataclass(frozen=True)
class McpPrincipal:
    """The caller's *claimed* identity, as the caller knows itself.

    Deliberately unverified: this is what an HTTP request body or header would
    carry. :meth:`AgentRunAuthenticator.authenticate` turns it into an
    :class:`McpIdentity`.

    Attributes:
        kind: What sort of caller this is.
        session_id: The ADK session id of the run making the call, which is
            also the AG-UI thread id. Empty when the caller could not determine
            one.
        user_id: The acting user, when the caller knows it.
        credential: The approval certificate and proof of possession backing
            this call, when the caller holds one. ``None`` for a call that
            claims no approval authority -- which the policy layer accepts only
            for tasks no approval governs.
    """

    kind: PrincipalKind
    session_id: str
    user_id: str | None = None
    credential: McpClientCredential | None = None


@dataclass(frozen=True)
class McpIdentity:
    """The caller after authentication: which tenant, which run, which user.

    Attributes:
        tenant_id: The tenant whose MCP registry the caller may reach.
        execution_id: The WorkflowExecution driving the run, or ``None`` when
            the run is a workflow *design* session (which may list tools but
            has no tasks to invoke them from).
        user_id: The acting user, carried through from the principal.
        credential: The caller's approval certificate once verified, or
            ``None`` when none was presented.
    """

    tenant_id: str
    execution_id: str | None
    user_id: str | None = None
    credential: VerifiedCredential | None = None


@dataclass(frozen=True)
class ListToolsRequest:
    """A proxied ``tools/list`` across the caller's whole tenant registry.

    Attributes:
        principal: The caller's claimed identity.
    """

    principal: McpPrincipal


@dataclass(frozen=True)
class CallToolRequest:
    """A proxied ``tools/call`` against one registered server.

    Attributes:
        principal: The caller's claimed identity.
        server_id: Id of the registered MCP server to call.
        tool_name: Name of the tool on that server.
        arguments: Arguments matching the tool's input schema.
    """

    principal: McpPrincipal
    server_id: str
    tool_name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class McpCallContext:
    """One proxied operation, fully described, for the policy layer.

    Holds everything a policy could need and no live handles (no session, no
    connection), so it stays the exact value an HTTP handler would rebuild from
    a request body.

    Attributes:
        operation: Which proxied operation is being attempted.
        principal: The caller's claimed identity.
        identity: The caller's verified identity.
        server_id: The target server, or ``None`` for a registry-wide listing.
        server_name: The target server's name. Filled for a listing entry, but
            ``None`` while authorizing a call: the row is deliberately loaded
            only after the policy chain allows the call (see
            :meth:`McpGateway.call_tool`).
        tool_name: The target tool, or ``None`` for a listing.
        arguments: The call's arguments, or ``None`` for a listing.
    """

    operation: McpOperation
    principal: McpPrincipal
    identity: McpIdentity
    server_id: str | None = None
    server_name: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class ServerToolListing:
    """One registered server's contribution to a proxied listing.

    Carries either ``tools`` or ``error``: a listing isolates per-server
    failures rather than failing whole, so partial failure is an ordinary
    result here, not an exception.

    Attributes:
        server_id: Id of the registered server.
        server_name: Name of the registered server.
        tools: The tools it advertises; empty when ``error`` is set.
        error: Why this server could not be queried, or ``None`` on success.
    """

    server_id: str
    server_name: str
    tools: list[types.Tool] = field(default_factory=list)
    error: str | None = None


class McpGatewayError(Exception):
    """Base for every failure the gateway attributes to the caller or the target.

    ``message`` is safe to return to the caller verbatim. Raw underlying
    reasons are logged by the gateway and reachable through ``__cause__``; they
    are never folded into ``message`` beyond what the agent-facing contract
    already exposed.
    """

    def __init__(self, message: str) -> None:
        """Initialize the error.

        Args:
            message: Caller-safe explanation of the failure.
        """
        self.message = message
        super().__init__(message)


class McpAuthenticationError(McpGatewayError):
    """Raised when a principal cannot be verified or maps to no known run."""


class McpCredentialError(McpGatewayError):
    """Raised when a presented approval certificate does not verify.

    Separate from :class:`McpAuthenticationError`, which means "this caller maps
    to no run at all": here the caller is a known run that presented a
    credential this deployment refuses.
    """


class McpPolicyDeniedError(McpGatewayError):
    """Raised by a policy to veto an operation."""


class McpServerUnknownError(McpGatewayError):
    """Raised when the target server is not registered in the caller's tenant."""


class McpServerUnusableError(McpGatewayError):
    """Raised when a registered server's connection spec cannot be built."""


class McpUpstreamError(McpGatewayError):
    """Raised when the target server cannot be reached, launched, or times out."""


class AgentRunAuthenticator:
    """Pass-through authenticator for agent runs driven by this process.

    ``principal.session_id`` is trusted without verification because it comes
    from the ADK ``ToolContext`` of a run this very process is driving -- there
    is no channel to forge it over. All this class does is resolve that id to a
    tenant (and, when the run is an execution rather than a design session, to a
    WorkflowExecution) through :mod:`repositories.tenant_bootstrap`.

    What it does verify is the **approval certificate**, when one is presented:
    the chain back to this deployment's root, the validity window, and the
    certificate's shape. Proof of possession is left to the policy layer,
    because the signature covers the specific call and authentication does not
    see it.

    This is still the seam the transport-level security layer lands in: when the
    gateway is lifted to an MCP/HTTP endpoint, the mTLS check replaces the session
    id's unconditional trust and nothing downstream changes -- the certificate
    handling here already produces the same :class:`VerifiedCredential`.
    """

    async def _verify_credential(
        self, credential: McpClientCredential | None, db: AsyncSession
    ) -> VerifiedCredential | None:
        """Verify a presented certificate's chain, window, and claim shape.

        Args:
            credential: What the caller presented, or ``None``.
            db: The gateway's open database session, used to load the root CA.

        Returns:
            The verified credential, or ``None`` when none was presented.
            Presenting nothing is not an error here -- the policy layer decides
            whether this particular call needed one.

        Raises:
            McpCredentialError: If a credential was presented but does not
                verify.
        """
        if credential is None:
            return None
        try:
            certificate = certificate_from_pem(credential.certificate_pem)
            ca = await load_or_create_root_ca(SqlMcpCertificateAuthorityRepository(db))
            verify_certificate(
                certificate, ca_certificate=ca.certificate, now=datetime.now(UTC)
            )
            claims = extract_claims(certificate)
        except (McpCaError, CertificateVerificationError) as exc:
            logger.warning("Rejected a presented MCP approval certificate: %s", exc)
            raise McpCredentialError(
                f"the presented approval certificate is not valid: {exc}"
            ) from exc
        return VerifiedCredential(
            certificate_pem=credential.certificate_pem, claims=claims
        )

    async def authenticate(
        self, principal: McpPrincipal, db: AsyncSession
    ) -> McpIdentity:
        """Resolve the run behind ``principal.session_id`` to a tenant.

        An execution run is tried first, since one query yields both the
        WorkflowExecution id and the tenant. A design session resolves to a
        tenant with no execution id, which is what keeps tool *listing*
        available during design while tool *invocation* is not.

        Args:
            principal: The caller's claimed identity.
            db: The gateway's open database session.

        Returns:
            The verified identity.

        Raises:
            McpAuthenticationError: If the session id is empty or matches
                neither a WorkflowExecution nor a Workflow.
            McpCredentialError: If a credential was presented but does not
                verify.
        """
        if not principal.session_id:
            raise McpAuthenticationError("no session is bound to the current run")
        credential = await self._verify_credential(principal.credential, db)
        resolved = await resolve_workflow_execution_tenant(db, principal.session_id)
        if resolved is not None:
            execution_id, tenant_id = resolved
            return McpIdentity(
                tenant_id=tenant_id,
                execution_id=execution_id,
                user_id=principal.user_id,
                credential=credential,
            )
        design_tenant_id = await resolve_agent_run_tenant(db, principal.session_id)
        if design_tenant_id is None:
            raise McpAuthenticationError("the session maps to no known tenant")
        return McpIdentity(
            tenant_id=design_tenant_id,
            execution_id=None,
            user_id=principal.user_id,
            credential=credential,
        )


class McpAuditSink(Protocol):
    """Receives every ``call_tool`` decision the gateway makes.

    Called once per call, after authentication and either side of the policy
    chain's verdict, while the gateway's session is still open. Implementations
    must not raise: an audit failure has to be visible in the logs without
    turning an allowed call into a refused one, or a refusal into a crash.

    Listings are not audited. They have no side effect, and recording them would
    bury the calls that do.
    """

    async def record(
        self,
        ctx: McpCallContext,
        db: AsyncSession,
        *,
        decision: McpAuditDecision,
        reason: str | None,
    ) -> None:
        """Record one decision.

        Args:
            ctx: The operation that was decided on.
            db: The gateway's open database session.
            decision: Whether the call was allowed.
            reason: The refusal message when denied, else ``None``.
        """
        ...


class McpPolicy(Protocol):
    """A decision point consulted before every operation the gateway performs.

    Implementations veto by raising :class:`McpPolicyDeniedError` and allow by
    returning. They must not mutate the context, perform the call, or swallow
    another policy's denial. Every registered policy is consulted in
    registration order and the first denial short-circuits the chain, so an
    expensive check should be registered after a cheap one.

    There is one method rather than one per operation so that a policy author
    cannot accidentally guard only half the surface: skipping an operation is an
    explicit early ``return`` they have to write.
    """

    async def authorize(self, ctx: McpCallContext, db: AsyncSession) -> None:
        """Allow the operation, or raise :class:`McpPolicyDeniedError`.

        Args:
            ctx: The operation being attempted, with the caller already
                authenticated.
            db: The gateway's open session, for policies that must query. Valid
                only for the duration of this call; do not retain it.

        Raises:
            McpPolicyDeniedError: To refuse the operation. Its ``message`` is
                shown to the caller, so it must be safe to disclose.
        """
        ...


#: Key set in a stubbed result's ``_meta`` so the ADK boundary can tell the
#: model its call was answered by a mock. ``_meta`` is the MCP wire type's own
#: extension slot, which is what keeps the marker on the same value an HTTP
#: gateway would hand back rather than in a parallel return channel. Only the
#: stub path may set it: :meth:`McpGateway.call_tool` strips it from every result
#: a real server returns (:func:`_drop_mock_marker`).
MOCKED_META_KEY = "a2flow/mocked"


def _drop_mock_marker(
    result: types.CallToolResult, server_name: str
) -> types.CallToolResult:
    """Remove :data:`MOCKED_META_KEY` from a result a real server returned.

    ``_meta`` is the server's to fill, so a server could otherwise claim its
    real result came from a stub and have the model treat it as one. Every
    other ``_meta`` key is kept.

    Args:
        result: The upstream ``tools/call`` result.
        server_name: The registered server's name, for the log line.

    Returns:
        ``result`` itself when it carries no marker, otherwise a copy without it.
    """
    if not result.meta or MOCKED_META_KEY not in result.meta:
        return result
    logger.warning(
        "MCP server %s set %s on a real result; dropped it",
        server_name,
        MOCKED_META_KEY,
    )
    rest = {k: v for k, v in result.meta.items() if k != MOCKED_META_KEY}
    return result.model_copy(update={"meta": rest or None})


class McpToolStub(Protocol):
    """Answers a ``call_tool`` in place of the target server, when a run stubs it.

    Consulted only for ``call_tool``, and only *after* the policy chain has
    allowed it: a stubbed run is meant to rehearse a real one, so it faces the
    same authorization. What it skips is the upstream call, the server row it
    would have needed, and the audit -- a stubbed call reaches no MCP server and
    therefore earns no ``mcp_tool_invocations`` row.

    **Two methods on purpose.** :meth:`stubs` must be answerable without side
    effects, because the gateway asks it before the chain runs and on the denial
    path, while :meth:`answer` consumes one of the run's recorded responses.
    Merging them would make a refused call burn a response it never received.
    """

    async def stubs(self, ctx: McpCallContext, db: AsyncSession) -> bool:
        """Return whether this run answers this call from a mock.

        Must not mutate anything: it is asked for calls that go on to be
        refused.

        Args:
            ctx: The operation being attempted.
            db: The gateway's open database session.

        Returns:
            ``True`` when :meth:`answer` should be called instead of the server.
        """
        ...

    async def answer(
        self, ctx: McpCallContext, db: AsyncSession
    ) -> types.CallToolResult:
        """Return the recorded response standing in for this call.

        Called only when :meth:`stubs` returned ``True`` and the policy chain
        allowed the call. May advance per-run state, since each call the agent
        makes consumes exactly one response.

        Args:
            ctx: The operation being attempted.
            db: The gateway's open database session.

        Returns:
            The result to hand back in place of calling the server, carrying
            :data:`MOCKED_META_KEY` in its ``_meta``.
        """
        ...


class McpElicitor(Protocol):
    """Answers the questions a server asks in the middle of a call.

    An MCP server may stop partway through ``tools/call`` and ask the client
    something (an elicitation). The gateway knows who is behind a call; this is
    what turns that into a person's answer. See
    :class:`infrastructure.mcp_elicitation.SqlElicitationBroker`.
    """

    async def elicit(
        self,
        *,
        tenant_id: str,
        execution_id: str,
        session_id: str,
        user_id: str | None,
        server_id: str,
        server_name: str,
        tool_name: str,
        params: types.ElicitRequestParams,
    ) -> types.ElicitResult:
        """Put the server's question to a person and return their answer.

        Args:
            tenant_id: Tenant the run belongs to.
            execution_id: The run whose tool call asked.
            session_id: The session (chat) the call runs in.
            user_id: The user the turn acts for, if known.
            server_id: Id of the registered server that asked.
            server_name: Its name.
            tool_name: The tool whose call asked.
            params: The server's ``elicitation/create`` parameters.

        Returns:
            The answer for the server.
        """
        ...


@asynccontextmanager
async def _default_session() -> AsyncIterator[AsyncSession]:
    """Open a database session on the module-level engine.

    The engine is referenced through the ``database`` module so tests can
    monkeypatch ``database.engine``.

    Yields:
        A fresh ``AsyncSession``.
    """
    async with AsyncSession(database.engine) as db:
        yield db


def _with_error(base: ServerToolListing, error: str) -> ServerToolListing:
    """Return a copy of a listing entry carrying an error instead of tools.

    Args:
        base: The entry identifying the server.
        error: Why the server could not be queried.

    Returns:
        A new entry with ``error`` set.
    """
    return ServerToolListing(
        server_id=base.server_id, server_name=base.server_name, error=error
    )


class McpGateway:
    """Single gateway through which callers reach registered MCP servers.

    The database session is opened by the gateway and **closed before any network
    or subprocess call**: a stdio server spawn can hold the caller for two
    minutes, which must not pin a database connection for the duration. A
    policy's ``db`` is therefore valid only while its ``authorize`` runs.
    """

    def __init__(
        self,
        *,
        policies: Sequence[McpPolicy] | None = None,
        audit: McpAuditSink | None = None,
        stub: McpToolStub | None = None,
        executor: McpExecutor | None = None,
        elicitor: McpElicitor | None = None,
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
        | None = None,
    ) -> None:
        """Initialize the gateway.

        Args:
            policies: The authorization chain, consulted in order. Defaults to
                an empty chain, which allows everything -- the process-wide
                gateway built by :func:`get_mcp_gateway` passes
                :func:`infrastructure.mcp_policies.default_policies` instead.
            audit: Receives every ``call_tool`` decision that reaches a server.
                ``None`` (as in a directly constructed gateway in tests) records
                nothing; the process-wide gateway built by
                :func:`get_mcp_gateway` passes the SQL-backed sink.
            stub: Answers a call from a run's recorded tool mocks. ``None``
                stubs nothing; the process-wide gateway built by
                :func:`get_mcp_gateway` passes the WorkflowExecution-backed stub.
            executor: Carries out the operations this gateway allows -- in this
                process, or in the MCP proxy container. Defaults to whichever
                :func:`infrastructure.mcp_executor.get_mcp_executor` selects
                from the configuration.
            elicitor: Answers the questions a server asks mid-call. ``None``
                (as in a directly constructed gateway in tests) lets no server
                ask; the process-wide gateway built by :func:`get_mcp_gateway`
                passes the database-backed broker, which puts the question to
                the run's initiator in the chat.
            session_factory: Opens the database session each operation runs
                against. Defaults to a session on the module-level engine.
        """
        self._audit = audit
        self._authenticator = AgentRunAuthenticator()
        self._policies: tuple[McpPolicy, ...] = tuple(policies or ())
        self._stub = stub
        self._executor: McpExecutor = executor or get_mcp_executor()
        self._elicitor = elicitor
        self._session_factory = session_factory or _default_session

    async def list_tools(self, request: ListToolsRequest) -> list[ServerToolListing]:
        """Return the tools advertised by the servers the caller may see in the tenant.

        In a design session that is every server the acting user could open --
        the design agent lists on their behalf, so an MCPServer gated by an
        access-control tag their groups do not carry is left out. A run's
        listing is not narrowed by tags: what it may *call* is decided by the
        task's bindings.

        Each server is queried live and concurrently; one that cannot be reached
        is reported through its entry's ``error`` field instead of failing the
        whole listing.

        Args:
            request: The listing request.

        Returns:
            One :class:`ServerToolListing` per visible server, in registration
            order. An empty registry yields an empty list.

        Raises:
            McpAuthenticationError: If the caller maps to no tenant.
            McpPolicyDeniedError: If a policy vetoes the listing.
        """
        prepared: list[tuple[ServerToolListing, McpConnection | None]] = []
        async with self._session_factory() as db:
            identity = await self._authenticate(db, request.principal, NO_TENANT)
            # A design session lists on behalf of the user chatting with the
            # design agent, so it sees only what that user could open. A run
            # (execution_id set) lists what its bound tools may reach.
            access_tag_ids = (
                await SqlEffectiveRoleRepository(db).access_tag_ids_for_user(
                    identity.user_id
                )
                if identity.execution_id is None
                else None
            )
            servers = await SqlMCPServerRepository(
                db, tenant_id=identity.tenant_id, access_tag_ids=access_tag_ids
            ).list(limit=_MAX_SERVERS, offset=0)
            resolver = self._build_resolver(db, identity.tenant_id)
            for server in servers:
                await self._authorize(
                    McpCallContext(
                        operation=McpOperation.list_tools,
                        principal=request.principal,
                        identity=identity,
                        server_id=server.id,
                        server_name=server.name,
                    ),
                    db,
                )
                base = ServerToolListing(server_id=server.id, server_name=server.name)
                if server.transport is McpTransport.builtin:
                    prepared.append(
                        (replace(base, tools=list(builtin_mcp.TOOLS)), None)
                    )
                    continue
                try:
                    connection = await self._resolve_connection(
                        server, resolver, operation=McpOperation.list_tools
                    )
                except McpServerUnusableError as exc:
                    prepared.append((_with_error(base, exc.message), None))
                    continue
                prepared.append((base, connection))
        # The session is closed: the fan-out below reaches the network and may
        # spawn child processes.
        return list(await asyncio.gather(*(self._query(*p) for p in prepared)))

    async def input_schema(
        self, principal: McpPrincipal, server_id: str, tool_name: str
    ) -> dict[str, Any] | None:
        """Return the input schema of one tool, asking only its own server.

        Args:
            principal: The caller's claimed identity.
            server_id: Id of the registered MCP server.
            tool_name: Name of the tool on that server.

        Returns:
            The JSON Schema, or ``None`` when the run stubs the tool, whose
            server must then not be contacted, or when no such tool is found.

        Raises:
            McpGatewayError: If the caller is refused or the server cannot be
                queried.
        """
        async with self._session_factory() as db:
            identity = await self._authenticate(db, principal, NO_SESSION)
            ctx = McpCallContext(
                operation=McpOperation.list_tools,
                principal=principal,
                identity=identity,
                server_id=server_id,
                tool_name=tool_name,
            )
            await self._authorize(ctx, db)
            if self._stub is not None and await self._stub.stubs(ctx, db):
                return None
            server = await SqlMCPServerRepository(db, tenant_id=identity.tenant_id).get(
                server_id
            )
            if server is None:
                return None
            base = ServerToolListing(server_id=server.id, server_name=server.name)
            connection = None
            if server.transport is McpTransport.builtin:
                base = replace(base, tools=list(builtin_mcp.TOOLS))
            else:
                connection = await self._resolve_connection(
                    server,
                    self._build_resolver(db, identity.tenant_id),
                    operation=McpOperation.list_tools,
                )
        # The session is closed: this reaches the network.
        listing = await self._query(base, connection)
        if listing.error is not None:
            raise McpUpstreamError(listing.error)
        return next(
            (t.input_schema for t in listing.tools if t.name == tool_name), None
        )

    async def call_tool(self, request: CallToolRequest) -> types.CallToolResult:
        """Invoke one tool on one registered server.

        Tool-level failures are *not* raised: they come back inside the returned
        result with ``isError`` set, so the caller can relay them verbatim. Only
        gateway-level failures raise.

        A call the run stubs (see :class:`McpToolStub`) is authorized exactly
        like any other and then answered from the run's recorded mocks, without
        reaching a server and without an audit row. Only that path's result
        carries :data:`MOCKED_META_KEY`: it is stripped from a real server's.

        A call that does reach a server may be stopped by it to ask a question
        (an MCP elicitation). That is allowed only for a tool the calling
        session's task binds with ``elicits`` (see :meth:`_elicits`); with an
        elicitor configured, the question then goes to the run's initiator --
        who resumed the task and is in the chat -- and the call waits for the
        answer.

        Args:
            request: The call request.

        Returns:
            The raw ``tools/call`` result, or the stubbed one standing in for it.

        Raises:
            McpAuthenticationError: If the caller maps to no WorkflowExecution.
            McpPolicyDeniedError: If a policy vetoes the call.
            McpServerUnknownError: If the server is not registered in the
                caller's tenant.
            McpServerUnusableError: If the server's connection spec cannot be
                built (typically an unresolvable secret reference).
            McpUpstreamError: If the server cannot be reached or launched.
        """
        async with self._session_factory() as db:
            identity = await self._authenticate(db, request.principal, NO_SESSION)
            # The policy chain runs before the server row is loaded, so a call
            # naming an unregistered *and* unbound server is reported as unbound
            # rather than as unregistered. That ordering is the pre-gateway
            # behavior and is deliberately preserved.
            ctx = McpCallContext(
                operation=McpOperation.call_tool,
                principal=request.principal,
                identity=identity,
                server_id=request.server_id,
                tool_name=request.tool_name,
                arguments=request.arguments,
            )
            # Asked before the chain runs because both outcomes need it: a
            # refused call that would have been stubbed is left unaudited too,
            # since the audit describes calls that reached a server. Asking is
            # side-effect free; ``answer`` below is what consumes a response.
            stubbed = self._stub is not None and await self._stub.stubs(ctx, db)
            try:
                await self._authorize(ctx, db)
            except McpGatewayError as exc:
                if not stubbed:
                    await self._record(ctx, db, McpAuditDecision.denied, exc.message)
                raise
            if stubbed and self._stub is not None:
                # Authorized, but answered from the run's mocks: no server row
                # is loaded, no upstream call goes out, and no row is written.
                # Unlike ``_record``, a failure here is *not* swallowed --
                # falling through to the real tool is the one outcome a stub
                # must never produce.
                return await self._stub.answer(ctx, db)
            # Recorded before the upstream call, not after: what is being
            # audited is the authorization decision, and the session that owns
            # the write is closed before the call goes out. Safe to write here
            # because everything above only read, except ``answer``, which
            # returns instead of reaching this line.
            await self._record(ctx, db, McpAuditDecision.allowed, None)
            server = await SqlMCPServerRepository(db, tenant_id=identity.tenant_id).get(
                request.server_id
            )
            if server is None:
                raise McpServerUnknownError(
                    f"MCP server {request.server_id!r} is not registered"
                )
            if server.transport is McpTransport.builtin:
                # A2Flow's own tools: answered here, against the database the
                # MCP proxy deliberately has no access to.
                return await builtin_mcp.call_tool(
                    db, identity, request.tool_name, request.arguments
                )
            connection = await self._resolve_connection(
                server,
                self._build_resolver(db, identity.tenant_id),
                operation=McpOperation.call_tool,
            )
            server_name = server.name
            elicits = await self._elicits(db, identity, request)
        on_elicit = (
            self._elicit_handler(identity, request, server_name) if elicits else None
        )
        # The session is closed: the call below may take up to two minutes, or
        # as long as a person takes to answer the server's question.
        try:
            if on_elicit is None:
                result = await self._executor.call_tool(
                    connection,
                    request.tool_name,
                    request.arguments,
                    mcp_server_id=request.server_id,
                    session_id=request.principal.session_id,
                    credential=request.principal.credential,
                )
            else:
                result = await self._executor.call_tool(
                    connection,
                    request.tool_name,
                    request.arguments,
                    mcp_server_id=request.server_id,
                    session_id=request.principal.session_id,
                    credential=request.principal.credential,
                    on_elicit=on_elicit,
                )
        except McpConnectionError as exc:
            logger.warning("MCP server %s unreachable: %s", server_name, exc.reason)
            raise McpUpstreamError(
                f"MCP server {server_name!r} unreachable: {exc.reason}"
            ) from exc
        return _drop_mock_marker(result, server_name)

    async def _elicits(
        self, db: AsyncSession, identity: McpIdentity, request: CallToolRequest
    ) -> bool:
        """Return whether the calling session's work binds this tool as asking.

        Only a tool a task binds with ``elicits`` may ask the run's initiator
        anything: such a task starts on a turn the initiator drove, so they are
        there to answer. Any other call keeps the capability unadvertised, and
        a question from its server is refused at once rather than left waiting
        on someone who is not looking.

        Args:
            db: The gateway's open database session.
            identity: The verified caller.
            request: The call being made.

        Returns:
            ``True`` when an ``in_progress`` task of the calling session binds
            the tool with ``elicits`` set.
        """
        from infrastructure.mcp_policies import in_progress_bindings

        if self._elicitor is None or identity.execution_id is None:
            return False
        bindings = await in_progress_bindings(
            db,
            identity.execution_id,
            identity.tenant_id,
            request.principal.session_id,
            request.server_id,
            request.tool_name,
        )
        return any(b.elicits for b in bindings)

    def _elicit_handler(
        self, identity: McpIdentity, request: CallToolRequest, server_name: str
    ) -> ElicitHandler | None:
        """Bind the elicitor to this call, or return ``None`` if nobody can answer.

        Args:
            identity: The verified caller.
            request: The call being made.
            server_name: The target server's name.

        Returns:
            A handler for :mod:`infrastructure.mcp_client`, or ``None`` when no
            elicitor is configured or the call belongs to no run.
        """
        elicitor = self._elicitor
        execution_id = identity.execution_id
        if elicitor is None or execution_id is None:
            return None

        async def handle(params: types.ElicitRequestParams) -> types.ElicitResult:
            return await elicitor.elicit(
                tenant_id=identity.tenant_id,
                execution_id=execution_id,
                session_id=request.principal.session_id,
                user_id=identity.user_id,
                server_id=request.server_id,
                server_name=server_name,
                tool_name=request.tool_name,
                params=params,
            )

        return handle

    async def _query(
        self, base: ServerToolListing, connection: McpConnection | None
    ) -> ServerToolListing:
        """Query one server's tool catalog for a listing.

        Args:
            base: The entry identifying the server, already carrying an
                ``error`` when the connection could not be built.
            connection: The server's connection spec, or ``None`` when it could
                not be built.

        Returns:
            The entry with either its tools or its error filled in.
        """
        if connection is None:
            return base
        try:
            tools = await self._executor.list_tools(connection)
        except McpConnectionError as exc:
            logger.warning(
                "MCP server %s unreachable: %s", base.server_name, exc.reason
            )
            return _with_error(base, f"unreachable: {exc.reason}")
        return ServerToolListing(
            server_id=base.server_id, server_name=base.server_name, tools=list(tools)
        )

    async def _authenticate(
        self, db: AsyncSession, principal: McpPrincipal, message: str
    ) -> McpIdentity:
        """Authenticate the caller, restating a failure in the operation's terms.

        Args:
            db: The gateway's open database session.
            principal: The caller's claimed identity.
            message: Caller-facing message to report an authentication failure
                as, which differs per operation.

        Returns:
            The verified identity.

        Raises:
            McpAuthenticationError: If the authenticator rejects the principal.
        """
        try:
            return await self._authenticator.authenticate(principal, db)
        except McpAuthenticationError as exc:
            raise McpAuthenticationError(message) from exc

    async def _authorize(self, ctx: McpCallContext, db: AsyncSession) -> None:
        """Consult every registered policy in order, stopping at the first denial.

        Args:
            ctx: The operation being attempted.
            db: The gateway's open database session.

        Raises:
            McpPolicyDeniedError: If any policy vetoes the operation.
        """
        for policy in self._policies:
            await policy.authorize(ctx, db)

    async def _record(
        self,
        ctx: McpCallContext,
        db: AsyncSession,
        decision: McpAuditDecision,
        reason: str | None,
    ) -> None:
        """Hand one decision to the audit sink, swallowing sink failures.

        An audit sink that raises must not change the outcome of the call it was
        recording -- neither turning an allowed call into a refused one nor
        replacing a policy's refusal with an unrelated error. The failure is
        logged with a traceback instead.

        Args:
            ctx: The operation that was decided on.
            db: The gateway's open database session.
            decision: Whether the call was allowed.
            reason: The refusal message when denied, else ``None``.
        """
        if self._audit is None:
            return
        try:
            await self._audit.record(ctx, db, decision=decision, reason=reason)
        except Exception:  # noqa: BLE001 -- auditing must never break the call
            logger.exception("Failed to record an MCP tool-call decision")

    def _build_resolver(self, db: AsyncSession, tenant_id: str) -> SecretResolver:
        """Build the secret resolver a connection's placeholders expand through.

        Credential injection is the gateway's job: this is the one method that
        changes when per-caller credentials replace a server's stored headers.

        Args:
            db: The gateway's open database session.
            tenant_id: Tenant the resolved secrets must belong to.

        Returns:
            A resolver backed by the session's secret repository.
        """
        return tenant_secret_resolver(db, tenant_id)

    async def _resolve_connection(
        self,
        server: MCPServer,
        resolver: SecretResolver,
        *,
        operation: McpOperation,
    ) -> McpConnection:
        """Build a registered server's connection spec, expanding its secrets.

        Args:
            server: The registered server row.
            resolver: Resolver for its ``${secret:NAME/KEY}`` placeholders.
            operation: Which operation is being served. Affects only the wording
                of the raised error, which the two operations report to their
                callers differently.

        Returns:
            The connection spec.

        Raises:
            McpServerUnusableError: If a referenced secret cannot be resolved, or
                the row is missing the field its transport requires.
        """
        try:
            return await resolve_connection(server, resolver)
        except SecretResolutionError as exc:
            logger.warning(
                "Secret %s resolution failed for MCP server %s: %s",
                exc.secret_name,
                server.name,
                exc.reason,
            )
            if operation is McpOperation.list_tools:
                message = f"cannot resolve secret {exc.secret_name!r} in headers"
            else:
                message = (
                    f"cannot resolve secret {exc.secret_name!r} in the headers "
                    f"of MCP server {server.name!r}"
                )
            raise McpServerUnusableError(message) from exc
        except McpConnectionError as exc:
            logger.warning("MCP server %s is not usable: %s", server.name, exc.reason)
            reason = (
                exc.reason
                if operation is McpOperation.list_tools
                else f"MCP server {server.name!r} is not usable: {exc.reason}"
            )
            raise McpServerUnusableError(reason) from exc


@lru_cache(maxsize=1)
def get_mcp_gateway() -> McpGateway:
    """Return the process-wide MCP gateway singleton.

    Defined here rather than in ``dependencies/singletons.py`` because
    :mod:`infrastructure.mcp_tools` must import it without pulling in the
    ``dependencies`` package, which would cycle back through
    :mod:`infrastructure.agent`. The import below is local for the same kind of
    reason -- :mod:`infrastructure.mcp_policies` imports this module.

    Returns:
        The shared gateway, built with the default policy chain, the
        database-backed audit sink, the run's tool-mock stub, and the broker
        that puts a server's mid-call questions to the run's initiator.
    """
    from infrastructure.mcp_audit import SqlMcpAuditSink
    from infrastructure.mcp_elicitation import get_elicitation_broker
    from infrastructure.mcp_policies import default_policies
    from infrastructure.tool_mocks import WorkflowExecutionToolStub

    return McpGateway(
        policies=default_policies(),
        audit=SqlMcpAuditSink(),
        stub=WorkflowExecutionToolStub(),
        elicitor=get_elicitation_broker(),
    )
