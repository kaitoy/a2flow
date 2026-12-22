"""Judging, without a browser, whether a ``render_a2ui`` form can be drawn.

In the general chat the browser runs the turn, so it notices a form it cannot
draw and tells the agent. A turn the server runs has no browser to do so, and the
user would face an error banner until they asked for the form again. This
reaches the browser's verdict with ``a2ui-core``, the Python implementation of
A2UI that ``ag-ui-adk`` depends on. ``tests/a2ui_forms.json`` holds the forms
both sides are tested against.
"""

import json
import logging
from functools import lru_cache
from typing import Any

from a2ui.core import A2uiError
from a2ui.core.catalog import Catalog, CatalogApi
from a2ui.core.processing import MessageProcessor
from a2ui.core.processing.message_processor import MessageProcessorOptions
from a2ui.core.validation import ValidationConfig

from infrastructure.client_tools import a2ui_context
from models.form_call import FormFunction

logger = logging.getLogger(__name__)

#: The functions whose ``arguments`` go to an MCP tool.
_TOOL_FUNCTIONS = [f.value for f in FormFunction]

#: ``code`` of the tool result that tells the agent its form could not be drawn,
#: as ``@ag-ui/a2ui-middleware`` and ``frontend/src/lib/api.ts`` write it.
RENDER_FAILED_CODE = "a2ui_render_failed"

#: A2UI version of the operations the app builds, like ``A2UI_PROTOCOL_VERSION``
#: in ``frontend/src/lib/a2uiCatalogId.ts``.
_PROTOCOL_VERSION = "1.0"

#: Component properties the browser takes with an ``@``, a2ui-core only without.
_BARE_NAMES = {"@checks": "checks", "@accessibility": "accessibility"}

#: Strict, except that a component nothing refers to is simply not drawn.
_OPTIONS = MessageProcessorOptions(
    validation_config=ValidationConfig(allow_orphan_components=True)
)


@lru_cache(maxsize=1)
def _catalog() -> CatalogApi:
    """Return the catalog a form must satisfy, built once per process.

    It is the one offered to the agent, made as strict as the browser: that
    document tolerates properties it does not define. Closing a component takes
    naming the properties every component has, which it otherwise leaves out.
    """
    # The catalog comes first in the contract, and the usage guide after it.
    offered = json.loads(a2ui_context()[0].value)
    for component in offered["components"].values():
        component["unevaluatedProperties"] = False
        component.setdefault("allOf", []).append(
            {"$ref": "common_types.json#/$defs/ComponentCommon"}
        )
    return Catalog.from_json(offered)


def form_rejection(arguments: str) -> str | None:
    """Tell why the browser could not draw the form a ``render_a2ui`` call describes.

    Args:
        arguments: The call's arguments, as the JSON the agent wrote.

    Returns:
        What is wrong with the form, or ``None`` when it can be drawn -- or when
        judging it failed for a reason of our own, which is logged.
    """
    try:
        args = json.loads(arguments)
    except ValueError:
        return "The arguments must be complete, valid JSON."
    surface_id = args.get("surfaceId") if isinstance(args, dict) else None
    if not isinstance(surface_id, str) or not surface_id.strip():
        return "The arguments require a non-empty surfaceId."
    components = args.get("components")
    if _has_legacy_binding(components):
        return (
            'A data binding is written {"@path": "/name"}; '
            '{"path": "/name"} is not a binding.'
        )
    try:
        catalog = _catalog()
        MessageProcessor([catalog], options=_OPTIONS).process_messages(
            _operations(surface_id, catalog.id, components, args.get("data"))
        )
    except A2uiError as exc:
        return str(exc)
    except Exception:
        logger.exception("could not judge an A2UI form")
    return None


def _operations(
    surface_id: str, catalog_id: str, components: Any, data: Any
) -> list[dict[str, Any]]:
    """Build the operations the browser builds from the call's arguments."""
    if isinstance(components, list):
        components = [
            {_BARE_NAMES.get(k, k): v for k, v in c.items()}
            if isinstance(c, dict)
            else c
            for c in components
        ]
    bodies: list[dict[str, Any]] = [
        {"createSurface": {"surfaceId": surface_id, "catalogId": catalog_id}},
        {"updateComponents": {"surfaceId": surface_id, "components": components}},
    ]
    if data is not None:
        bodies.append({"updateDataModel": {"surfaceId": surface_id, "value": data}})
    return [{"version": _PROTOCOL_VERSION, **body} for body in bodies]


def _has_legacy_binding(components: Any) -> bool:
    """Whether any value is an A2UI v0.9 data binding, ``{"path": "/name"}``.

    The browser's middleware refuses those, while a2ui-core reads one inside a
    button's ``context`` as a plain object. The arguments of a tool a form calls
    are the tool's own, so a ``path`` there is a plain value.
    """
    stack = [components]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if value.keys() == {"path"} and isinstance(value["path"], str):
                return True
            args = value.get("args")
            if value.get("@call") in _TOOL_FUNCTIONS and isinstance(args, dict):
                stack.extend(v for k, v in args.items() if k != "arguments")
                continue
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return False
