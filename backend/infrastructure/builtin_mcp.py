"""A2Flow's built-in MCP server: tools that ship with A2Flow itself.

Every tenant has one ``mcp_servers`` row with the ``builtin`` transport (see
:func:`models.mcp_server.builtin_server_row`), seeded at startup and with each
new tenant. It is a real row so everything keyed on a registered server -- task tool bindings,
the gateway's policy chain, the tool-call audit, tool mocks, access-control
tags -- works for it unchanged.

What differs is only where a call ends up: :class:`infrastructure.mcp_gateway
.McpGateway` and :class:`services.mcp_server.MCPServerService` answer a
``builtin`` row from this module, in the backend process, instead of handing a
connection to the MCP executor. The tools here need the database, which the MCP
proxy container deliberately does not have, and they are A2Flow's own code, not
third-party code to sandbox.

Tools:

* ``send_email`` -- queues a plain-text email to each recipient on the same
  outgoing queue notification email uses (:mod:`services.email_queue_worker`
  delivers it), so retries, rate limiting and the **Outbound emails** admin
  screen all apply. Any address is accepted: what keeps the agent honest is the
  task binding's input approval, under which an approver signs off on the exact
  recipients, subject and body.
* ``convert_session_file`` -- renders a Markdown session file of the calling run
  as a PDF or a Word document (:mod:`infrastructure.document_render`) and adds
  the result as a new session file, so a document drafted with the agent can be
  sent in the format people expect. It only writes into the run's own session,
  so a design can leave its arguments out of input approval.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp import types
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure.secret_cipher import get_secret_cipher
from models.constraints import BodyText, ShortText
from models.outbound_email import OutboundEmailCreate
from models.session_file import SessionFileOrigin
from models.user import SYSTEM_USER_ID
from repositories.exceptions import NotFoundError, SessionFileValidationError
from repositories.outbound_email import SqlOutboundEmailRepository
from repositories.system_settings import SqlSystemSettingsRepository
from services.session_file import build_session_file_store
from services.system_settings import SystemSettingsService

if TYPE_CHECKING:
    # The gateway imports this module, so its identity type is for typing only.
    from infrastructure.mcp_gateway import McpIdentity

logger = logging.getLogger(__name__)

#: Name of the email-sending tool.
SEND_EMAIL_TOOL = "send_email"

#: Most recipients one ``send_email`` call may address.
MAX_RECIPIENTS = 20


class SendEmailArguments(BaseModel):
    """Arguments of ``send_email``; its JSON schema is the tool's input schema."""

    model_config = ConfigDict(extra="forbid")

    to: Annotated[
        list[EmailStr],
        Field(
            min_length=1,
            max_length=MAX_RECIPIENTS,
            description="Recipient email addresses. Each gets its own copy.",
        ),
    ]
    # A line break in a header is refused by ``email.message`` only when the
    # queued row is sent, so it is refused here, where the agent can see why.
    subject: Annotated[
        ShortText,
        Field(pattern=r"^[^\r\n]*$", description="Subject line, on one line."),
    ]
    body: Annotated[BodyText, Field(description="Plain-text message body.")]


#: Name of the document-conversion tool.
CONVERT_SESSION_FILE_TOOL = "convert_session_file"


class ConvertSessionFileArguments(BaseModel):
    """Arguments of ``convert_session_file``; its JSON schema is the input schema."""

    model_config = ConfigDict(extra="forbid")

    file_id: Annotated[
        str,
        Field(
            min_length=1,
            description="Id of the Markdown session file to convert, as "
            "list_session_files reports it.",
        ),
    ]
    format: Annotated[
        Literal["pdf", "docx"],
        Field(description='"pdf" for a PDF, "docx" for a Word document.'),
    ]


#: The tools the built-in server advertises.
TOOLS: list[types.Tool] = [
    types.Tool(
        name=SEND_EMAIL_TOOL,
        description=(
            "Send a plain-text email to one or more addresses. The message is "
            "queued and delivered by A2Flow's mail relay; the result lists the "
            "queued message ids."
        ),
        input_schema=SendEmailArguments.model_json_schema(),
    ),
    types.Tool(
        name=CONVERT_SESSION_FILE_TOOL,
        description=(
            "Convert a Markdown file of this run's session into a PDF or a Word "
            "document, added to the session as a new file beside the original. "
            "Headings, paragraphs, bold and italic text, lists, tables and code "
            "blocks carry over. The result names the new file's id and name."
        ),
        input_schema=ConvertSessionFileArguments.model_json_schema(),
    ),
]


def _error(message: str) -> types.CallToolResult:
    """Return a tool-level failure the agent can read and act on."""
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)], is_error=True
    )


async def _send_email(
    db: AsyncSession, identity: "McpIdentity", arguments: dict[str, Any]
) -> types.CallToolResult:
    """Run ``send_email``; see :func:`call_tool` for the parameters."""
    try:
        args = SendEmailArguments.model_validate(arguments)
    except ValidationError as exc:
        return _error(f"Invalid arguments: {exc}")
    settings = SystemSettingsService(
        SqlSystemSettingsRepository(db), get_secret_cipher()
    )
    if await settings.resolve_smtp() is None:
        return _error("Email delivery is not configured on this A2Flow deployment.")
    repo = SqlOutboundEmailRepository(db, tenant_id=identity.tenant_id)
    # Queued as the system user: the person behind the call is already on the
    # tool-call audit record the gateway wrote for it.
    ids = [
        repo.stage(
            OutboundEmailCreate(to_email=to, subject=args.subject, body=args.body),
            user_id=SYSTEM_USER_ID,
        ).id
        for to in args.to
    ]
    await db.commit()
    return types.CallToolResult(
        content=[
            types.TextContent(
                type="text",
                text=f"Queued {len(ids)} message(s): {', '.join(ids)}",
            )
        ]
    )


async def _convert_session_file(
    db: AsyncSession, identity: "McpIdentity", arguments: dict[str, Any]
) -> types.CallToolResult:
    """Run ``convert_session_file``; see :func:`call_tool` for the parameters."""
    # Deferred: reportlab, python-docx and markdown-it are heavy to import, and
    # most processes never convert a file.
    from infrastructure.document_render import CONTENT_TYPES, render

    try:
        args = ConvertSessionFileArguments.model_validate(arguments)
    except ValidationError as exc:
        return _error(f"Invalid arguments: {exc}")
    execution_id = identity.execution_id
    if execution_id is None:
        return _error("convert_session_file works only inside a workflow run.")
    settings = get_settings()
    store = build_session_file_store(
        db,
        tenant_id=identity.tenant_id,
        max_file_bytes=settings.session_file_max_bytes,
        max_total_bytes=settings.session_files_max_total_bytes,
    )
    try:
        source = await store.get(execution_id, args.file_id)
    except NotFoundError:
        return _error(f"No file {args.file_id!r} in this session.")
    try:
        markdown = source.data.decode("utf-8")
    except UnicodeDecodeError:
        return _error(f"{source.name!r} is not a Markdown text file.")
    # A ``.env``-style name has no stem to keep, so it keeps the whole name.
    stem = source.name.rsplit(".", 1)[0] or source.name
    try:
        # Rendering is CPU-bound: keep it off the event loop.
        data = await asyncio.to_thread(render, markdown, args.format)
    except Exception as exc:
        # The renderers refuse what they cannot lay out -- python-docx a
        # control character, reportlab a table cell taller than a page. That
        # is the document's problem, so the agent hears it like any other.
        logger.warning("convert_session_file failed on %s", args.file_id, exc_info=True)
        return _error(
            f"Could not convert {source.name!r} to {args.format}: {exc}. "
            "Simplify the content it names, write it as a new file, and retry."
        )
    try:
        stored = await store.add(
            execution_id,
            name=f"{stem}.{args.format}",
            data=data,
            content_type=CONTENT_TYPES[args.format],
            origin=SessionFileOrigin.agent,
            user_id=identity.user_id or SYSTEM_USER_ID,
        )
    except SessionFileValidationError as exc:
        return _error(exc.reason)
    return types.CallToolResult(
        content=[
            types.TextContent(
                type="text",
                text=f"Added {stored.name!r} (id: {stored.id}, "
                f"{stored.size_bytes} bytes) to the session.",
            )
        ]
    )


#: Each built-in tool's handler, keyed by tool name.
_HANDLERS: dict[
    str,
    Callable[
        [AsyncSession, "McpIdentity", dict[str, Any]],
        Awaitable[types.CallToolResult],
    ],
] = {
    SEND_EMAIL_TOOL: _send_email,
    CONVERT_SESSION_FILE_TOOL: _convert_session_file,
}


async def call_tool(
    db: AsyncSession,
    identity: "McpIdentity",
    tool_name: str,
    arguments: dict[str, Any],
) -> types.CallToolResult:
    """Run one built-in tool.

    Like a remote server's, a failure comes back inside the result with
    ``isError`` set rather than being raised.

    Args:
        db: A database session; this call commits it.
        identity: The authenticated caller: the tenant the call is made in,
            the run it comes from (``convert_session_file`` works on that run's
            session files) and the acting user.
        tool_name: The tool to run.
        arguments: Its arguments.

    Returns:
        The tool's result.
    """
    handler = _HANDLERS.get(tool_name)
    if handler is None:
        return _error(f"Unknown tool: {tool_name}")
    return await handler(db, identity, arguments)
