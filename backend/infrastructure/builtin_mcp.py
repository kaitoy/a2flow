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
"""

from typing import Annotated, Any

from mcp import types
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.secret_cipher import get_secret_cipher
from models.constraints import BodyText, ShortText
from models.outbound_email import OutboundEmailCreate
from models.user import SYSTEM_USER_ID
from repositories.outbound_email import SqlOutboundEmailRepository
from repositories.system_settings import SqlSystemSettingsRepository
from services.system_settings import SystemSettingsService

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
    )
]


def _error(message: str) -> types.CallToolResult:
    """Return a tool-level failure the agent can read and act on."""
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)], is_error=True
    )


async def call_tool(
    db: AsyncSession, tenant_id: str, tool_name: str, arguments: dict[str, Any]
) -> types.CallToolResult:
    """Run one built-in tool.

    Like a remote server's, a failure comes back inside the result with
    ``isError`` set rather than being raised.

    Args:
        db: A database session; this call commits it.
        tenant_id: The tenant the call is made in.
        tool_name: The tool to run.
        arguments: Its arguments.

    Returns:
        The tool's result.
    """
    if tool_name != SEND_EMAIL_TOOL:
        return _error(f"Unknown tool: {tool_name}")
    try:
        args = SendEmailArguments.model_validate(arguments)
    except ValidationError as exc:
        return _error(f"Invalid arguments: {exc}")
    settings = SystemSettingsService(
        SqlSystemSettingsRepository(db), get_secret_cipher()
    )
    if await settings.resolve_smtp() is None:
        return _error("Email delivery is not configured on this A2Flow deployment.")
    repo = SqlOutboundEmailRepository(db, tenant_id=tenant_id)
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
