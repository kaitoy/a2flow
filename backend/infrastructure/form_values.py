"""Giving the values of a form their types back.

A form holds whatever a person enters as text, ``"8080"`` for a port. Shared by
the tools a form calls (:mod:`infrastructure.form_calls`) and the data a task
collects (:mod:`infrastructure.data_collection`).
"""

import json
import math
from typing import Any


def _scalar(text: str) -> int | float | None:
    """Return the number or boolean a text spells in JSON, else ``None``."""
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if isinstance(value, int | float) else None


def has_scalar_text(value: Any) -> bool:
    """Whether a value is, or holds, text that spells a number or a boolean."""
    if isinstance(value, dict):
        return any(map(has_scalar_text, value.values()))
    if isinstance(value, list):
        return any(map(has_scalar_text, value))
    return isinstance(value, str) and _scalar(value) is not None


def coerce_to_schema(value: Any, schema: Any) -> Any:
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
        return [coerce_to_schema(item, items) for item in value]
    if isinstance(value, dict):
        fields: dict[str, Any] = next(
            (v["properties"] for v in variants if "properties" in v), {}
        )
        return {k: coerce_to_schema(v, fields.get(k)) for k, v in value.items()}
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
