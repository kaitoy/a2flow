"""Collecting a task's data, to the shape of its DataSchema.

A task bound to a :class:`models.data_schema.DataSchema` collects some of its
fields, each from where the field says (:class:`models.data_schema.DataFilledBy`).

What a person enters comes from a form. The agent draws the form as it likes, under two conventions
that let the server recognize it and read it: its ``surfaceId`` is
``record_<task id>``, and the input for a field binds to ``/record/<key>``.

* :func:`collection_form_error` checks such a form when it is drawn, so the agent
  can write it again before anyone sees it.
* :func:`collected_values` checks what was submitted. Nothing the browser says
  about the form is trusted here: the task comes from the call the agent made.

What a tool answered is copied from the tool's own result, as the session recorded
it: :func:`tool_values` is told by the agent which call and where in its result,
never the value, so a value cannot be mistyped or made up on the way.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

from config import get_settings
from infrastructure.form_values import coerce_to_schema
from models.data_schema import DataField, DataFieldType, DataFilledBy
from models.mcp_tool_mock import REQUEST_INPUT_TOOL, find_mock
from models.workflow_task import WorkflowTaskRead, WorkflowTaskStatus

#: What the ``surfaceId`` of a task's collection form starts with.
SURFACE_PREFIX = "record_"

#: Where a collection form's inputs keep their values in its data model.
RECORD_KEY = "record"

#: The agent tool whose results fields may be filled in from.
CALL_MCP_TOOL = "call_mcp_tool"

#: Longest text a field holds.
_MAX_TEXT = 4000


def collection_task_id(arguments: str) -> str | None:
    """Return the task a ``render_a2ui`` call collects data for, if it does.

    Args:
        arguments: The call's arguments, as the JSON the agent wrote.

    Returns:
        The task id its ``surfaceId`` names, or ``None`` for any other form.
    """
    try:
        args = json.loads(arguments)
    except ValueError:
        return None
    surface_id = args.get("surfaceId") if isinstance(args, dict) else None
    if not isinstance(surface_id, str) or not surface_id.startswith(SURFACE_PREFIX):
        return None
    return surface_id.removeprefix(SURFACE_PREFIX)


def assigned_fields(
    fields: Sequence[DataField], field_keys: Sequence[str]
) -> list[DataField]:
    """Return the fields a task collects: those it names, or all when it names none.

    A key the schema has since lost is ignored.
    """
    return [f for f in fields if not field_keys or f.key in field_keys]


def filled_by(fields: Iterable[DataField], origin: DataFilledBy) -> list[DataField]:
    """Return the fields whose value comes from ``origin``."""
    return [f for f in fields if f.filled_by is origin]


def missing_data(
    task: WorkflowTaskRead,
    fields: Sequence[DataField],
    collected: Mapping[str, Any],
    tool_mocks: list[dict[str, Any]],
) -> str | None:
    """Tell what a task still has to collect before it can be ``completed``.

    A test run that mocks ``request_input`` may go without its forms, which are
    never drawn.

    Args:
        task: The task about to be completed.
        fields: The fields it collects.
        collected: What the run's record holds so far.
        tool_mocks: The tool mocks of the run.

    Returns:
        What is missing and how to get it, or ``None`` when nothing is.
    """
    asks_nobody = find_mock(tool_mocks, None, REQUEST_INPUT_TOOL) is not None
    if (
        filled_by(fields, DataFilledBy.form)
        and task.data_submitted_at is None
        and not asks_nobody
    ):
        return (
            "its form has not been submitted: render it with surfaceId "
            f"{SURFACE_PREFIX + task.id!r} and wait for the answer"
        )
    absent = [
        f.key
        for f in filled_by(fields, DataFilledBy.tool)
        if f.required and f.key not in collected
    ]
    if absent:
        return (
            f"{', '.join(absent)} must come from a tool's result: call the tool, then "
            "record_tool_result"
        )
    return None


def submission_times(fields: Iterable[DataField]) -> dict[str, str]:
    """Return the present time for each field that holds a submission time."""
    now = _utc(datetime.now(UTC).replace(microsecond=0))
    return {f.key: now for f in filled_by(fields, DataFilledBy.submission_time)}


def collection_form_error(
    arguments: str,
    task: WorkflowTaskRead | None,
    fields: Sequence[DataField],
) -> str | None:
    """Tell why a form cannot collect a task's data.

    Args:
        arguments: The ``render_a2ui`` call's arguments, already found drawable.
        task: The task its ``surfaceId`` names, if it is one of this session's.
        fields: The fields a person enters in that task.

    Returns:
        What the agent has to change, or ``None`` when the form is sound.
    """
    if task is None or task.data_schema_id is None:
        return (
            f"A surfaceId starting with {SURFACE_PREFIX!r} is only for the form that "
            "collects the data of one of your tasks that has a data_schema."
        )
    if task.status is not WorkflowTaskStatus.in_progress:
        return f"Set task {task.id} in_progress before rendering its form."
    if not fields:
        return (
            "This task has nothing for a person to enter; do not render a form for it."
        )
    args = json.loads(arguments)
    inputs = _record_inputs(args.get("components"))
    expected = {f.key: f for f in fields}
    data = args.get("data")
    initial = data.get(RECORD_KEY) if isinstance(data, dict) else None
    used = inputs.keys() | (initial.keys() if isinstance(initial, dict) else set())
    if unknown := sorted(used - expected.keys()):
        return (
            f"This task does not collect {', '.join(unknown)}. Bind inputs only to its "
            "own fields, and show other values as plain text."
        )
    if missing := [k for k in expected if k not in inputs]:
        paths = ", ".join(f"/{RECORD_KEY}/{k}" for k in missing)
        return f"The form needs an input whose value is bound to: {paths}."
    for key, field in expected.items():
        if error := _input_error(inputs[key], field):
            return f"Field {key}: {error}"
    return None


def _record_inputs(components: Any) -> dict[str, dict[str, Any]]:
    """Return the components bound to a record field, by the field's key."""
    prefix = f"/{RECORD_KEY}/"
    inputs = {}
    for component in components if isinstance(components, list) else []:
        value = component.get("value") if isinstance(component, dict) else None
        path = value.get("@path") if isinstance(value, dict) else None
        if isinstance(path, str) and path.startswith(prefix):
            inputs[path.removeprefix(prefix)] = component
    return inputs


def _input_error(component: Mapping[str, Any], field: DataField) -> str | None:
    """Tell why a component cannot take a field's value."""
    kind = component.get("component")
    if field.type is DataFieldType.boolean and kind != "CheckBox":
        # An untouched input submits nothing, which only a box makes a "No".
        return "use a CheckBox."
    if field.type is not DataFieldType.choice:
        return None
    if kind != "ChoicePicker" or component.get("variant") == "multipleSelection":
        return "use a mutuallyExclusive ChoicePicker."
    options = component.get("options")
    values = [
        o.get("value")
        for o in (options if isinstance(options, list) else [])
        if isinstance(o, dict)
    ]
    if component.get("optionsFrom") is not None or sorted(map(str, values)) != sorted(
        field.options
    ):
        return (
            "the options must be exactly the ones the schema allows: "
            f"{json.dumps(field.options, ensure_ascii=False)}."
        )
    return None


def collected_values(
    content: str, fields: Sequence[DataField]
) -> tuple[dict[str, Any], list[str]]:
    """Read and check the values a collection form was submitted with.

    A form holds what is entered as text, and a single choice as a list of one,
    so values are converted to their field's type first. An empty value counts as
    none. An input nobody touched is not sent at all: the whole record is absent
    from a form left blank, and a box nobody ticked says ``false``.

    Args:
        content: The form's answer, as the browser sent it.
        fields: The fields a person enters in the task.

    Returns:
        The values by field key, and what is wrong with them, empty when they may
        be stored.
    """
    try:
        answer = json.loads(content)
    except (ValueError, RecursionError):
        answer = None
    form = answer.get("values") if isinstance(answer, dict) else None
    raw = form.get(RECORD_KEY, {}) if isinstance(form, dict) else None
    if not isinstance(raw, dict):
        return {}, ["the form's answer holds no data"]
    known = {f.key: f for f in fields}
    if unknown := sorted(map(str, raw.keys() - known.keys())):
        return {}, [f"{', '.join(unknown)}: not a field of this form"]
    unticked = {
        f.key: False
        for f in fields
        if f.type is DataFieldType.boolean and raw.get(f.key) is None
    }
    return _checked({**raw, **unticked}, fields)


def _checked(
    raw: Mapping[str, Any], fields: Sequence[DataField]
) -> tuple[dict[str, Any], list[str]]:
    """Convert raw values to their fields' types and validate them.

    Args:
        raw: Values by field key; an empty one counts as none.
        fields: The fields to read from it.

    Returns:
        The values that are there, and what is wrong.
    """
    known = {f.key: f for f in fields}
    schema = {
        "type": "object",
        "properties": {f.key: _json_schema(f) for f in fields},
    }
    values = {
        key: value
        for key, field in known.items()
        if (value := _plain(raw.get(key), field)) not in (None, "")
    }
    values = coerce_to_schema(values, schema)
    errors = [
        f"{f.label}: required" for f in fields if f.required and f.key not in values
    ]
    validator = Draft202012Validator(schema, format_checker=FormatChecker(["date"]))
    # A datetime that could not be read is left as it was, without its "Z".
    for error in validator.iter_errors(values):
        field = known[str(error.absolute_path[0])]
        errors.append(f"{field.label}: {_expected(field)}")
    return values, errors


def tool_values(
    events: Sequence[Any],
    server_id: str,
    tool_name: str,
    places: Mapping[str, Any],
    fields: Sequence[DataField],
    since: datetime | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Copy values from the result of a tool's latest call in the session.

    Args:
        events: The ADK session's events, oldest first.
        server_id: The MCP server of the tool.
        tool_name: The tool.
        places: By field key, a JSON Pointer into what ``call_mcp_tool`` returned
            under ``result``. It leads through text that holds JSON, too.
        fields: The fields the task fills in from tools.
        since: When the task started. Earlier answers belong to other tasks.

    Returns:
        The values by field key, and what is wrong with them.
    """
    known = {f.key: f for f in fields}
    if not places or (unknown := sorted(places.keys() - known.keys())):
        names = ", ".join(known) or "none"
        what = f"{', '.join(unknown)}: not one of them" if places else "name a field"
        return {}, [f"the fields this task fills in from tools are {names}; {what}"]
    result = _latest_result(events, server_id, tool_name, since)
    if result is None:
        return {}, [
            f"{tool_name!r} has not been called since the task started, or its last "
            "call failed; call it with call_mcp_tool first, not in the same response"
        ]
    raw = {}
    for key, pointer in places.items():
        value = _at(result, pointer)
        # A form's text becomes a number where one is due; here the reverse too.
        is_text = known[key].type in (DataFieldType.string, DataFieldType.choice)
        if is_text and isinstance(value, int | float):
            value = json.dumps(value)
        if value is None or value == "" or isinstance(value, dict | list):
            return {}, [f"{key}: {pointer!r} does not lead to a value in the result"]
        raw[key] = value
    return _checked(raw, [known[key] for key in places])


def _latest_result(
    events: Sequence[Any], server_id: str, tool_name: str, since: datetime | None
) -> Any:
    """Return the ``result`` of a tool's last call, or ``None``.

    ``None`` too when that call failed, is still unanswered, or was answered
    before ``since``: an older result is not what the task got.
    """
    if since is not None and since.tzinfo is None:
        # SQLite hands timestamps back naive; they are stored in UTC.
        since = since.replace(tzinfo=UTC)
    start = since.timestamp() if since is not None else 0.0
    calls: set[str | None] = set()
    latest: dict[str, Any] = {}
    for event in events:
        for call in event.get_function_calls():
            args = call.args or {}
            if (
                call.name == CALL_MCP_TOOL
                and args.get("server_id") == server_id
                and args.get("tool_name") == tool_name
            ):
                calls.add(call.id)
                latest = {}
        for response in event.get_function_responses():
            if response.id in calls and event.timestamp >= start:
                latest = response.response or {}
    return latest.get("result")


def _at(value: Any, pointer: Any) -> Any:
    """Follow a JSON Pointer, reading text that holds JSON on the way."""
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        return None
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (ValueError, RecursionError):
                return None
        if isinstance(value, dict):
            value = value.get(token)
        elif isinstance(value, list) and token.isdecimal() and int(token) < len(value):
            value = value[int(token)]
        else:
            return None
    return value


def _utc(at: datetime) -> str:
    """Write a time in UTC, taking one without an offset as local time."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=ZoneInfo(get_settings().timezone))
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _plain(value: Any, field: DataField) -> Any:
    """Strip what a component wraps a value in: a list of one, a time, spaces."""
    if isinstance(value, list) and len(value) <= 1:
        value = value[0] if value else None
    if isinstance(value, str):
        value = value.strip()
        if field.type is DataFieldType.date:
            value = value.partition("T")[0]
        elif field.type is DataFieldType.datetime:
            try:
                value = _utc(datetime.fromisoformat(value))
            except (ValueError, OverflowError):
                return value.rstrip("Z")
    return value


def _json_schema(field: DataField) -> dict[str, Any]:
    """Return the JSON Schema of a field's value."""
    match field.type:
        case DataFieldType.number:
            return {"type": "number"}
        case DataFieldType.boolean:
            return {"type": "boolean"}
        case DataFieldType.date:
            return {"type": "string", "format": "date"}
        case DataFieldType.datetime:
            return {"type": "string", "pattern": "Z$"}
        case DataFieldType.choice:
            return {"type": "string", "enum": list(field.options)}
        case _:
            # jsonb cannot hold a NUL character.
            return {"type": "string", "maxLength": _MAX_TEXT, "pattern": r"^[^\x00]*$"}


def _expected(field: DataField) -> str:
    """Say what a valid value of a field is."""
    match field.type:
        case DataFieldType.number:
            return "must be a number"
        case DataFieldType.boolean:
            return "must be true or false"
        case DataFieldType.date:
            return "must be a date such as 2026-01-31"
        case DataFieldType.datetime:
            return "must be a time such as 2026-01-31T09:00:00Z"
        case DataFieldType.choice:
            return "must be one of the listed options"
        case _:
            return f"must be text of at most {_MAX_TEXT} characters"
