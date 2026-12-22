"""Calling a task's MCP tool on behalf of a form, without running the agent.

The person filling in a form is not the agent, so this is narrower than
:func:`infrastructure.mcp_tools.call_mcp_tool`: only a tool the workflow's
design marked ``callable_from_forms``, on a task the session has in progress.
The call itself takes the same path -- the task's certificate, the gateway's
policy chain, its audit and the run's mocks.

Who may use a given form is the caller's to check
(:meth:`services.workflow_execution.WorkflowExecutionService.authorize_form_call`).
"""

import asyncio
import json
import logging
import math
import time
from typing import Any

from a2ui.core import A2uiError
from a2ui.core.state import DataModel
from mcp import types
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure import database
from infrastructure.mcp_gateway import (
    McpGatewayError,
    McpPrincipal,
    PrincipalKind,
    get_mcp_gateway,
)
from infrastructure.mcp_policies import in_progress_bindings
from infrastructure.mcp_tools import invoke_tool
from models.form_call import (
    FormCallCreate,
    FormCallResult,
    FormFunction,
    FormOption,
    ValidWhen,
)
from repositories.exceptions import SessionInputValidationError

logger = logging.getLogger(__name__)

#: How long a form waits for a tool. Far below what the agent allows: a person
#: is looking at a disabled button meanwhile.
FORM_CALL_TIMEOUT_SECONDS = 15.0

#: Most choices returned to a form.
MAX_OPTIONS = 1000

#: How long a tool's input schema is reused before its server is asked again.
SCHEMA_TTL_SECONDS = 300.0

_UNAVAILABLE = FormCallResult(available=False)

#: Input schemas by server id and tool name, each with when it was fetched. Per
#: process, and no larger than the number of tools opened to forms.
_schemas: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


async def call_tool_for_form(
    data: FormCallCreate,
    *,
    execution_id: str,
    tenant_id: str,
    session_id: str,
    user_id: str,
) -> FormCallResult:
    """Call the tool a form names and read its result the way the form asks.

    Args:
        data: The call.
        execution_id: The run the form belongs to.
        tenant_id: The run's tenant.
        session_id: The session that drew the form.
        user_id: The person filling it in.

    Returns:
        The check's verdict or the choices, or ``available=False`` when the
        tool failed, was refused, took too long, or answered with something the
        form cannot use.

    Raises:
        SessionInputValidationError: If no task in progress lets forms call the
            tool.
    """
    async with AsyncSession(database.engine) as db:
        bindings = await in_progress_bindings(
            db, execution_id, tenant_id, session_id, data.server_id, data.tool_name
        )
    if not any(b.callable_from_forms for b in bindings):
        raise SessionInputValidationError("forms may not call that tool")
    principal = McpPrincipal(
        kind=PrincipalKind.form, session_id=session_id, user_id=user_id
    )
    try:
        async with asyncio.timeout(FORM_CALL_TIMEOUT_SECONDS):
            arguments = await _typed_arguments(principal, data)
            result = await invoke_tool(
                principal, data.server_id, data.tool_name, arguments
            )
    except TimeoutError:
        logger.warning("tool %s took too long for a form", data.tool_name)
        return _UNAVAILABLE
    except McpGatewayError as exc:
        logger.info("tool %s refused to a form: %s", data.tool_name, exc.message)
        return _UNAVAILABLE
    payload = _payload(result)
    if result.is_error:
        logger.info("tool %s failed for a form: %s", data.tool_name, payload)
        return _UNAVAILABLE
    # Read like the form's own bindings are.
    model, pointer = DataModel(payload), data.select or ""
    try:
        found = model.has_path(pointer)
    except A2uiError:
        found = False
    if not found:
        # Read as "nothing found", a mistaken pointer would pass every value.
        logger.warning("%s of tool %s leads nowhere", data.select, data.tool_name)
        return _UNAVAILABLE
    selected = model.get(pointer)
    if data.function is FormFunction.check:
        accepted = bool(selected) is (data.valid_when is ValidWhen.truthy)
        return FormCallResult(available=True, valid=accepted)
    if not isinstance(selected, list):
        return _UNAVAILABLE
    return FormCallResult(
        available=True, options=_options(selected, data.value_key, data.label_key)
    )


async def _typed_arguments(
    principal: McpPrincipal, data: FormCallCreate
) -> dict[str, Any]:
    """Return the call's arguments with the types the tool declares.

    A form holds whatever a person enters or chooses as text, ``"8080"`` for a
    port. The tool's schema is needed only when some text could be meant as a
    number or a boolean.
    """
    if not _has_scalar_text(data.arguments):
        return data.arguments
    try:
        schema = await _input_schema(principal, data.server_id, data.tool_name)
    except McpGatewayError as exc:
        logger.info("no input schema for tool %s: %s", data.tool_name, exc.message)
        return data.arguments
    return {
        name: _coerce(value, ((schema or {}).get("properties") or {}).get(name))
        for name, value in data.arguments.items()
    }


async def _input_schema(
    principal: McpPrincipal, server_id: str, tool_name: str
) -> dict[str, Any] | None:
    """Return a tool's input schema, from the cache while it is fresh.

    The caller has checked that forms may call the tool. Only a schema that was
    found is kept: a failure is retried, and a mocked run learns nothing.

    Raises:
        McpGatewayError: If the server cannot be queried.
    """
    key = (server_id, tool_name)
    cached = _schemas.get(key)
    if cached and time.monotonic() - cached[0] < SCHEMA_TTL_SECONDS:
        return cached[1]
    schema = await get_mcp_gateway().input_schema(principal, server_id, tool_name)
    if schema is not None:
        _schemas[key] = (time.monotonic(), schema)
    return schema


def _scalar(text: str) -> int | float | None:
    """Return the number or boolean a text spells in JSON, else ``None``."""
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if isinstance(value, int | float) else None


def _has_scalar_text(value: Any) -> bool:
    """Whether a value is, or holds, text that spells a number or a boolean."""
    if isinstance(value, dict):
        return any(map(_has_scalar_text, value.values()))
    if isinstance(value, list):
        return any(map(_has_scalar_text, value))
    return isinstance(value, str) and _scalar(value) is not None


def _coerce(value: Any, schema: Any) -> Any:
    """Turn text into the number or boolean a JSON Schema asks for.

    Args:
        value: An argument, or a part of one.
        schema: Its schema. References in it are not followed.

    Returns:
        The converted value, or the same one where the schema accepts text, says
        nothing, or asks for something the text does not spell.
    """
    if not isinstance(schema, dict):
        return value
    # An optional argument is usually written as ``anyOf`` its type and null.
    variants = [schema, *(schema.get("anyOf") or []), *(schema.get("oneOf") or [])]
    variants = [v for v in variants if isinstance(v, dict)]
    if isinstance(value, list):
        items = next((v["items"] for v in variants if "items" in v), None)
        return [_coerce(item, items) for item in value]
    if isinstance(value, dict):
        fields: dict[str, Any] = next(
            (v["properties"] for v in variants if "properties" in v), {}
        )
        return {k: _coerce(v, fields.get(k)) for k, v in value.items()}
    if not isinstance(value, str) or (scalar := _scalar(value)) is None:
        return value
    accepted: set[str] = set()
    for variant in variants:
        declared = variant.get("type") or []
        accepted.update([declared] if isinstance(declared, str) else declared)
    if "string" in accepted:
        return value
    if isinstance(scalar, bool):
        return scalar if "boolean" in accepted else value
    if "integer" in accepted and scalar == int(scalar):
        return int(scalar)
    return scalar if "number" in accepted else value


def _payload(result: types.CallToolResult) -> Any:
    """Return a tool's structured result, or its text, parsed when it is JSON."""
    if result.structured_content is not None:
        return result.structured_content
    text = "\n".join(
        block.text for block in result.content if isinstance(block, types.TextContent)
    )
    try:
        return json.loads(text)
    except ValueError:
        return text


def _options(
    items: list[Any], value_key: str, label_key: str | None
) -> list[FormOption]:
    """Turn a tool's items into choices, leaving out those with no usable value.

    Args:
        items: Plain values, or objects holding them.
        value_key: The field of an object to submit.
        label_key: The field of an object to show, if not the same one.

    Returns:
        At most :data:`MAX_OPTIONS` choices with distinct values, in order.
    """
    options: dict[str, FormOption] = {}
    for item in items:
        is_object = isinstance(item, dict)
        value = item.get(value_key) if is_object else item
        if not isinstance(value, str | int | float) or value == "":
            continue
        label = item.get(label_key) if is_object and label_key else None
        if not isinstance(label, str | int | float) or label == "":
            label = value
        options.setdefault(str(value), FormOption(label=str(label), value=str(value)))
        if len(options) == MAX_OPTIONS:
            break
    return list(options.values())
