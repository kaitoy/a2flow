"""Tests for data schemas, and for the data a run's tasks collect through forms.

The runs are driven end to end with the scripted agent of
:mod:`tests.test_session_runner`: the agent's tools advance the tasks for real, a
turn draws the form, and the submission goes through the API.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from google.adk.events.event import Event
from google.genai import types
from httpx import AsyncClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.data_collection import (
    collected_values,
    collection_form_error,
    collection_task_id,
    missing_data,
    tool_values,
)
from infrastructure.input_request_tools import request_input
from infrastructure.workflow_task_tools import (
    list_workflow_tasks,
    record_tool_result,
    update_workflow_task,
)
from models.data_record import DataRecord
from models.data_schema import (
    DataField,
    DataFieldType,
    DataFilledBy,
    DataSchema,
    is_safe_change,
)
from models.execution_session import ExecutionSessionStatus
from models.workflow_execution import WorkflowExecution
from models.workflow_task import WorkflowTaskRead, WorkflowTaskStatus
from repositories.data_record import SqlDataRecordRepository
from services.session_runner import SessionRunner
from services.session_turn import MAX_FORM_REWRITES
from tests._a2ui import form_call, form_turn
from tests._engine import make_postgres_engine, make_sqlite_file_engine, pg_url
from tests._envelope import assert_err, assert_ok
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_users
from tests._workflow import (
    add_template,
    create_skill,
    discard_workflow_changes,
    generate_workflow,
    publish_workflow,
)
from tests.test_session_runner import ScriptedAgent, _session, runner_env

__all__ = ["runner_env"]  # the fixture, used by name

Env = tuple[AsyncClient, AsyncEngine, SessionRunner, MagicMock]

SCHEMAS = "/api/v1/data-schemas"
RECORDS = "/api/v1/data-records"
ADMIN = {"X-User-Id": "alice", "X-User-Roles": "admin"}

EC2_FIELDS: list[dict[str, Any]] = [
    {"key": "name", "label": "Name"},
    {
        "key": "size",
        "label": "Size",
        "type": "choice",
        "options": ["t3.micro", "m7i.large"],
    },
    {"key": "count", "label": "Count", "type": "number"},
    {"key": "comment", "label": "Comment", "required": False},
    {"key": "instance_id", "label": "Instance ID"},
]
REQUESTED = ["name", "size", "count"]


def _input(field: dict[str, Any]) -> dict[str, Any]:
    """Return the form input for one schema field."""
    key = field["key"]
    component = {
        "id": f"in_{key}",
        "component": "TextField",
        "label": field["label"],
        "value": {"@path": f"/record/{key}"},
    }
    if field.get("type") == "choice":
        component |= {
            "component": "ChoicePicker",
            "options": [{"label": o, "value": o} for o in field["options"]],
        }
    if field.get("type") == "boolean":
        component["component"] = "CheckBox"
    return component


def _form(surface_id: str, *keys: str, **overrides: Any) -> dict[str, Any]:
    """Return ``render_a2ui`` arguments for a form with an input per field."""
    inputs = [_input(f) for f in EC2_FIELDS if f["key"] in keys]
    root = {
        "id": "root",
        "component": "Column",
        "children": [i["id"] for i in inputs],
    }
    return {"surfaceId": surface_id, "components": [root, *inputs], **overrides}


def _answer(call_id: str, **record: Any) -> dict[str, Any]:
    content = {"status": "action", "name": "submit", "values": {"record": record}}
    return {"a2uiAction": {"toolCallId": call_id, "content": json.dumps(content)}}


def _ctx(execution: dict[str, Any]) -> Any:
    return SimpleNamespace(
        session=SimpleNamespace(id=execution["sessionId"]),
        user_id=execution["initiatorId"],
        state=None,
    )


def _input_url(execution: dict[str, Any]) -> str:
    return (
        f"/api/v1/workflow-executions/{execution['id']}"
        f"/sessions/{execution['sessionId']}/input"
    )


async def _schema(client: AsyncClient, name: str = "EC2 requests") -> dict[str, Any]:
    created: dict[str, Any] = assert_ok(
        await client.post(SCHEMAS, json={"name": name, "fields": EC2_FIELDS}),
        status=201,
    )
    return created


async def _run(
    client: AsyncClient, *steps: dict[str, Any], publish: bool = True
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Execute a workflow of ``steps`` in a row; return the run and its tasks."""
    skill = assert_ok(await client.get("/api/v1/agent-skills"))
    skill_id = skill[0]["id"] if skill else (await create_skill(client))["id"]
    # Names are unique; the test database starts empty.
    count = len(assert_ok(await client.get("/api/v1/workflows")))
    wf = await generate_workflow(client, skill_id, name=f"wf-{count}")
    previous: list[str] = []
    for index, step in enumerate(steps):
        template = await add_template(
            client, wf["id"], title=f"T{index}", depends_on_ids=previous, **step
        )
        previous = [template["id"]]
    if publish:
        await publish_workflow(client, wf["id"])
    execution: dict[str, Any] = assert_ok(
        await client.post(f"/api/v1/workflows/{wf['id']}/execute"), status=201
    )
    tasks = assert_ok(
        await client.get(
            f"/api/v1/workflow-executions/{execution['id']}/workflow-tasks"
        )
    )
    return execution, tasks


async def _draw(
    env: Env, execution: dict[str, Any], *forms: tuple[str, dict[str, Any]]
) -> ScriptedAgent:
    """Run a turn that draws the forms, each in a run of its own."""
    _client, _engine, runner, registry = env
    agent = ScriptedAgent(
        *(form_turn(form_call(call_id, form)) for call_id, form in forms)
    )
    registry.get.return_value = agent
    await runner.run_turn(execution["sessionId"], DEFAULT_TEST_TENANT_ID)
    return agent


async def _collect(
    env: Env, execution: dict[str, Any], task_id: str, call_id: str, **record: Any
) -> None:
    """Have the initiator fill in a task's form, and complete the task."""
    client = env[0]
    ctx = _ctx(execution)
    assert "error" not in await update_workflow_task(task_id, ctx, status="in_progress")
    await _draw(env, execution, (call_id, _form(f"record_{task_id}", *record)))
    assert_ok(
        await client.post(
            _input_url(execution),
            json=_answer(call_id, **record),
            headers={"X-User-Id": execution["initiatorId"]},
        ),
        status=202,
    )
    done = await update_workflow_task(task_id, ctx, status="completed")
    assert "error" not in done, done


async def _records(client: AsyncClient, schema_id: str, **params: Any) -> list[Any]:
    rows: list[Any] = assert_ok(
        await client.get(RECORDS, params={"schema": schema_id, **params}, headers=ADMIN)
    )
    return rows


# ---------- schemas ----------


async def test_schema_crud(workflow_client: AsyncClient) -> None:
    client = workflow_client
    schema = await _schema(client)
    assert [f["key"] for f in schema["fields"]] == [f["key"] for f in EC2_FIELDS]
    assert schema["fields"][0]["type"] == "string"
    assert_err(
        await client.post(SCHEMAS, json={"name": schema["name"], "fields": EC2_FIELDS}),
        "CONFLICT_UNIQUE",
        409,
    )
    url = f"{SCHEMAS}/{schema['id']}"
    updated = assert_ok(
        await client.patch(url, json={"fields": EC2_FIELDS[:1], "description": "d"})
    )
    assert (updated["name"], len(updated["fields"])) == (schema["name"], 1)
    assert len(assert_ok(await client.get(SCHEMAS))) == 1
    assert_ok(await client.delete(url))
    assert_err(await client.get(url), "NOT_FOUND", 404)


@pytest.mark.parametrize(
    "fields",
    [
        [],
        [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}],
        [{"key": "Not-ok", "label": "A"}],
        [{"key": "a", "label": "A", "type": "choice"}],
        [{"key": "a", "label": "A", "options": ["x"]}],
        [{"key": "a", "label": "A", "type": "datetime"}],
        [{"key": "a", "label": "A", "filledBy": "submission_time"}],
    ],
)
async def test_a_malformed_schema_is_refused(
    workflow_client: AsyncClient, fields: list[Any]
) -> None:
    response = await workflow_client.post(SCHEMAS, json={"name": "x", "fields": fields})
    assert_err(response, "VALIDATION_ERROR", 422)


async def test_writing_a_schema_takes_a_role(workflow_client: AsyncClient) -> None:
    response = await workflow_client.post(
        SCHEMAS,
        json={"name": "x", "fields": EC2_FIELDS},
        headers={"X-User-Id": "alice", "X-User-Roles": "requester"},
    )
    assert_err(response, "FORBIDDEN", 403)


async def test_a_template_binds_known_fields_of_a_schema(
    workflow_client: AsyncClient,
) -> None:
    client = workflow_client
    schema = await _schema(client)
    wf = await generate_workflow(client, (await create_skill(client))["id"])
    template = await add_template(
        client, wf["id"], dataSchemaId=schema["id"], dataFieldKeys=["name"]
    )
    url = f"/api/v1/workflow-task-templates/{template['id']}"
    for body in ({"dataFieldKeys": ["nope"]}, {"dataSchemaId": "missing"}):
        assert_err(await client.patch(url, json=body), "FOREIGN_KEY_VIOLATION", 422)
    kept = assert_ok(await client.patch(url, json={"title": "Other"}))
    assert (kept["dataSchemaId"], kept["dataFieldKeys"]) == (schema["id"], ["name"])
    assert_err(
        await client.delete(f"{SCHEMAS}/{schema['id']}"), "CONFLICT_REFERENCED", 409
    )
    cleared = assert_ok(await client.patch(url, json={"dataSchemaId": None}))
    assert (cleared["dataSchemaId"], cleared["dataFieldKeys"]) == (None, [])


# ---------- checking forms and values ----------

FIELDS = [DataField.model_validate(f) for f in EC2_FIELDS[:3]]


def _task(**overrides: Any) -> WorkflowTaskRead:
    values = {
        "id": "t1",
        "workflow_execution_id": "e1",
        "title": "Ask",
        "status": WorkflowTaskStatus.in_progress,
        "data_schema_id": "s1",
        "created_by": "u",
        "updated_by": "u",
    }
    return WorkflowTaskRead.model_validate({**values, **overrides})


def test_which_forms_collect_data() -> None:
    assert collection_task_id('{"surfaceId": "record_t1"}') == "t1"
    for arguments in ('{"surfaceId": "other"}', "[]", "{", "{}"):
        assert collection_task_id(arguments) is None


def test_what_a_task_still_has_to_collect() -> None:
    tool = DataField(key="id", label="ID", filled_by=DataFilledBy.tool)
    mock = {"mcpServerId": None, "toolName": "request_input"}
    done = _task(data_submitted_at="2026-12-23T00:00:00Z")
    assert "form" in str(missing_data(_task(), FIELDS, {}, []))
    # Only a run that mocks the asking goes without its form.
    assert missing_data(_task(), FIELDS, {}, [mock]) is None
    other = {**mock, "toolName": "request_approval"}
    assert missing_data(_task(), FIELDS, {}, [other]) is not None
    assert missing_data(done, FIELDS, {}, []) is None
    # A tool's value is needed too, and nothing else where there is no form.
    assert "record_tool_result" in str(missing_data(done, [*FIELDS, tool], {}, []))
    assert "record_tool_result" in str(missing_data(_task(), [tool], {}, [mock]))
    assert missing_data(_task(), [tool], {"id": "i-1"}, []) is None
    optional = tool.model_copy(update={"required": False})
    assert missing_data(_task(), [optional], {}, []) is None


def _tool_events(*calls: tuple[str, dict[str, Any]]) -> list[Event]:
    """Return a session's events for calls of the tool ``launch``, with their answers."""
    events = []
    for index, (server, answer) in enumerate(calls):
        call = types.FunctionCall(
            id=f"c{index}",
            name="call_mcp_tool",
            args={"server_id": server, "tool_name": "launch", "arguments": {}},
        )
        response = types.FunctionResponse(
            id=f"c{index}", name="call_mcp_tool", response=answer
        )
        for part in (
            types.Part(function_call=call),
            types.Part(function_response=response),
        ):
            events.append(
                Event(author="a", content=types.Content(role="user", parts=[part]))
            )
    return events


def _launched(instance_id: str) -> dict[str, Any]:
    launched = {
        "Instances": [
            {"InstanceId": instance_id, "At": "2026-12-23T09:00:00+09:00", "Cpus": 2}
        ]
    }
    return {
        "result": {
            "content": [json.dumps(launched)],
            "structured": {"response": {"json": json.dumps(launched)}},
        }
    }


TOOL_FIELDS = [
    DataField(key="id", label="ID", filled_by=DataFilledBy.tool),
    DataField(
        key="at", label="At", type=DataFieldType.datetime, filled_by=DataFilledBy.tool
    ),
    DataField(
        key="cpus", label="CPUs", type=DataFieldType.number, filled_by=DataFilledBy.tool
    ),
]


def test_values_are_copied_from_the_tool_s_last_result() -> None:
    events = _tool_events(
        ("s1", _launched("i-old")),
        ("s1", {"error": "throttled"}),
        ("s1", _launched("i-new")),
        ("s2", _launched("i-other-server")),
    )
    places = {
        "id": "/structured/response/json/Instances/0/InstanceId",
        "at": "/content/0/Instances/0/At",
        "cpus": "/content/0/Instances/0/Cpus",
    }
    assert tool_values(events, "s1", "launch", places, TOOL_FIELDS) == (
        {"id": "i-new", "at": "2026-12-23T00:00:00Z", "cpus": 2},
        [],
    )


def test_a_value_is_not_taken_from_an_older_result() -> None:
    """Not from before a failed or unanswered call, nor from before the task."""
    place = {"id": "/content/0/Instances/0/InstanceId"}
    good = ("s1", _launched("i-aaa"))
    failed = _tool_events(good, ("s1", {"error": "throttled"}))
    unanswered = _tool_events(good, good)[:-1]
    for events in (failed, unanswered):
        values, errors = tool_values(events, "s1", "launch", place, TOOL_FIELDS)
        assert (values, len(errors)) == ({}, 1)

    events = _tool_events(good)
    at = datetime.fromtimestamp(events[-1].timestamp, UTC)
    # SQLite hands times back naive.
    for since in (at, at.replace(tzinfo=None)):
        before, after = since - timedelta(seconds=1), since + timedelta(seconds=1)
        args = (events, "s1", "launch", place, TOOL_FIELDS)
        assert tool_values(*args, before)[0] == {"id": "i-aaa"}
        assert "since the task started" in tool_values(*args, after)[1][0]


def test_a_tool_s_number_or_boolean_can_be_a_choice() -> None:
    fields = [
        DataField(
            key=key,
            label=key,
            type=DataFieldType.choice,
            options=options,
            filled_by=DataFilledBy.tool,
        )
        for key, options in (("cpus", ["1", "2"]), ("on", ["true", "false"]))
    ]
    events = _tool_events(("s1", {"result": {"cpus": 2, "on": True}}))
    places = {"cpus": "/cpus", "on": "/on"}
    assert tool_values(events, "s1", "launch", places, fields) == (
        {"cpus": "2", "on": "true"},
        [],
    )


@pytest.mark.parametrize(
    ("server", "places", "error"),
    [
        ("s1", {}, "name a field"),
        ("s1", {"name": "/content/0"}, "not one of them"),
        ("s3", {"id": "/content/0"}, "has not been called"),
        ("s1", {"id": "/content/0/Instances/9/InstanceId"}, "does not lead"),
        ("s1", {"id": "/content/0/Instances"}, "does not lead"),
        ("s1", {"id": "i-typed-by-the-agent"}, "does not lead"),
        ("s1", {"id": None}, "does not lead"),
        ("s1", {"at": "/content/0/Instances/0/InstanceId"}, "must be a time"),
        ("s1", {"cpus": "/content/0/Instances/0/InstanceId"}, "must be a number"),
    ],
)
def test_a_place_that_holds_no_fitting_value_is_refused(
    server: str, places: dict[str, Any], error: str
) -> None:
    events = _tool_events(("s1", _launched("i-1")))
    _values, errors = tool_values(events, server, "launch", places, TOOL_FIELDS)
    assert error in "; ".join(errors)


async def test_discarding_changes_restores_what_a_task_collects(
    workflow_client: AsyncClient,
) -> None:
    client = workflow_client
    schema = await _schema(client)
    wf = await generate_workflow(client, (await create_skill(client))["id"])
    template = await add_template(
        client, wf["id"], dataSchemaId=schema["id"], dataFieldKeys=["name"]
    )
    await publish_workflow(client, wf["id"])
    url = f"/api/v1/workflow-task-templates/{template['id']}"
    assert_ok(await client.patch(url, json={"dataSchemaId": None}))
    await discard_workflow_changes(client, wf["id"])
    restored = assert_ok(await client.get(url))
    assert restored["dataSchemaId"] == schema["id"]
    assert restored["dataFieldKeys"] == ["name"]


NAME: dict[str, Any] = {"key": "name", "label": "Name"}
SIZE: dict[str, Any] = {
    "key": "size",
    "label": "Size",
    "type": "choice",
    "options": ["s", "m"],
}
OPTIONAL = {"required": False}


@pytest.mark.parametrize(
    ("fields", "safe"),
    [
        ([NAME, SIZE], True),
        ([SIZE, {**NAME, "label": "Host"}], True),
        ([NAME, {**SIZE, "options": ["l", "m", "s"]}], True),
        ([{**NAME, **OPTIONAL}, SIZE], True),
        ([NAME, SIZE, {"key": "x", "label": "X", **OPTIONAL}], True),
        # The form that registers a schema always sends a time as required.
        (
            [
                NAME,
                SIZE,
                {
                    "key": "x",
                    "label": "X",
                    "type": "datetime",
                    "filledBy": "submission_time",
                },
            ],
            True,
        ),
        ([NAME], False),
        ([{**NAME, "key": "host"}, SIZE], False),
        ([{**NAME, "key": "host", **OPTIONAL}, SIZE], False),
        ([{**NAME, "type": "number"}, SIZE], False),
        ([{**NAME, "filledBy": "tool"}, SIZE], False),
        ([NAME, {**SIZE, "options": ["s"]}], False),
        ([NAME, SIZE, {"key": "x", "label": "X"}], False),
        (
            [NAME, SIZE, {"key": "x", "label": "X", "type": "boolean", **OPTIONAL}],
            False,
        ),
    ],
)
def test_which_changes_disturb_no_user_of_a_schema(
    fields: list[dict[str, Any]], safe: bool
) -> None:
    old, new = (
        [DataField.model_validate(f) for f in each] for each in ([NAME, SIZE], fields)
    )
    assert is_safe_change(old, new) is safe


def test_an_optional_field_may_not_become_required() -> None:
    old = DataField(key="a", label="A", required=False)
    assert not is_safe_change([old], [old.model_copy(update={"required": True})])


_FIELDS = st.builds(
    DataField,
    key=st.from_regex(r"[a-z][a-z0-9_]{0,5}", fullmatch=True),
    label=st.just("Label"),
    type=st.sampled_from(
        [
            DataFieldType.string,
            DataFieldType.number,
            DataFieldType.boolean,
            DataFieldType.date,
        ]
    ),
    required=st.booleans(),
) | st.builds(
    DataField,
    key=st.from_regex(r"[a-z][a-z0-9_]{0,5}", fullmatch=True),
    label=st.just("Label"),
    type=st.just(DataFieldType.choice),
    options=st.lists(st.sampled_from(["s", "m", "l"]), min_size=1, unique=True),
    required=st.booleans(),
)


@given(
    fields=st.lists(_FIELDS, min_size=1, max_size=5, unique_by=lambda f: f.key),
    data=st.data(),
)
def test_a_schema_may_be_reordered_and_extended_but_not_cut(
    fields: list[DataField], data: st.DataObject
) -> None:
    reordered = data.draw(st.permutations(fields))
    # Longer than any drawn key, so it is always a new one.
    extra = DataField(key="extra_field", label="Extra", required=False)
    assert is_safe_change(fields, reordered)
    assert is_safe_change(fields, [*reordered, extra])
    assert not is_safe_change(fields, [*reordered[1:], extra])


async def test_a_field_added_meanwhile_leaves_an_open_form_usable(
    runner_env: Env,
) -> None:
    client = runner_env[0]
    fields = [NAME, SIZE]
    schema = assert_ok(
        await client.post(SCHEMAS, json={"name": "s", "fields": fields}), status=201
    )
    execution, (task,) = await _run(client, {"dataSchemaId": schema["id"]})
    await update_workflow_task(task["id"], _ctx(execution), status="in_progress")
    form = _form(f"record_{task['id']}")
    form["components"] += [_input(f) for f in fields]
    await _draw(runner_env, execution, ("f1", form))
    added = [*fields, {"key": "note", "label": "Note", **OPTIONAL}]
    assert_ok(await client.patch(f"{SCHEMAS}/{schema['id']}", json={"fields": added}))
    assert_ok(
        await client.post(
            _input_url(execution),
            json=_answer("f1", name="web", size=["s"]),
            headers={"X-User-Id": execution["initiatorId"]},
        ),
        status=202,
    )
    (row,) = await _records(client, schema["id"])
    assert row["data"] == {"name": "web", "size": "s"}


async def test_a_schema_in_use_keeps_its_fields(runner_env: Env) -> None:
    """Whether a template, only a published version, or only a run uses it."""
    client = runner_env[0]
    schema = await _schema(client)
    url = f"{SCHEMAS}/{schema['id']}"

    async def refused() -> None:
        changed = await client.patch(url, json={"fields": EC2_FIELDS[1:]})
        assert_err(changed, "DATA_SCHEMA_IN_USE", 409)
        assert_err(await client.delete(url), "CONFLICT_REFERENCED", 409)

    execution, (task,) = await _run(
        client, {"dataSchemaId": schema["id"], "dataFieldKeys": ["name"]}
    )
    await refused()
    # A safe change is stored all the same.
    note = {"key": "note", "label": "Note", "required": False}
    more = {"name": "Renamed", "fields": [*EC2_FIELDS, note]}
    changed = assert_ok(await client.patch(url, json=more))
    assert (changed["name"], changed["fields"][-1]["key"]) == ("Renamed", "note")

    # The live template lets go of it; the published version still collects for it.
    workflow = f"/api/v1/workflows/{execution['workflowId']}"
    (template,) = assert_ok(await client.get(f"{workflow}/task-templates"))
    assert_ok(
        await client.patch(
            f"/api/v1/workflow-task-templates/{template['id']}",
            json={"dataSchemaId": None},
        )
    )
    await refused()
    ctx = _ctx(execution)
    await update_workflow_task(task["id"], ctx, status="in_progress")
    await update_workflow_task(task["id"], ctx, status="skipped")
    await refused()

    # Published again without it, only an unfinished run would keep it as it is.
    await publish_workflow(client, execution["workflowId"])
    assert_ok(await client.patch(url, json={"fields": EC2_FIELDS[1:]}))
    # The version that names the lost field cannot be brought back.
    assert_err(
        await client.post(f"{workflow}/versions/1/restore"),
        "FOREIGN_KEY_VIOLATION",
        422,
    )


async def test_an_unfinished_run_keeps_a_schema_s_fields(runner_env: Env) -> None:
    client = runner_env[0]
    schema = await _schema(client)
    # A draft's test run: nothing is published.
    execution, (task,) = await _run(
        client, {"dataSchemaId": schema["id"]}, publish=False
    )
    workflow = f"/api/v1/workflows/{execution['workflowId']}"
    (template,) = assert_ok(await client.get(f"{workflow}/task-templates"))
    assert_ok(await client.delete(f"/api/v1/workflow-task-templates/{template['id']}"))
    url, body = f"{SCHEMAS}/{schema['id']}", {"fields": EC2_FIELDS[1:]}
    assert_err(await client.patch(url, json=body), "DATA_SCHEMA_IN_USE", 409)
    ctx = _ctx(execution)
    await update_workflow_task(task["id"], ctx, status="in_progress")
    await update_workflow_task(task["id"], ctx, status="failed")
    assert_ok(await client.patch(url, json=body))


def test_a_form_must_match_its_task() -> None:
    def error(form: dict[str, Any], task: WorkflowTaskRead | None = None) -> str | None:
        return collection_form_error(json.dumps(form), task or _task(), FIELDS)

    good = _form("record_t1", *REQUESTED)
    assert error(good) is None
    assert "in_progress" in str(error(good, _task(status="pending")))
    assert "only for" in str(collection_form_error(json.dumps(good), None, []))
    assert "/record/count" in str(error(_form("record_t1", "name", "size")))
    assert "comment" in str(error(_form("record_t1", *REQUESTED, "comment")))
    assert "instance_id" in str(
        error({**good, "data": {"record": {"instance_id": "i-1"}}})
    )
    picker = good["components"][2]
    assert picker["component"] == "ChoicePicker"
    picker["options"] = picker["options"][:1]
    assert "options" in str(error(good))
    flag = {"key": "ok", "label": "OK", "type": "boolean"}
    for kind, complaint in (("CheckBox", None), ("ChoicePicker", "use a CheckBox")):
        form = _form("record_t1")
        form["components"].append({**_input(flag), "component": kind})
        found = collection_form_error(
            json.dumps(form), _task(), [DataField.model_validate(flag)]
        )
        assert complaint in str(found) if complaint else found is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            {"name": " web ", "size": ["t3.micro"], "count": "2"},
            {"name": "web", "size": "t3.micro", "count": 2},
        ),
        ({"name": "123", "size": "m7i.large", "count": 1.5}, None),
    ],
)
def test_values_get_their_types(
    raw: dict[str, Any], expected: dict[str, Any] | None
) -> None:
    values, errors = collected_values(json.dumps({"values": {"record": raw}}), FIELDS)
    assert errors == []
    assert values == (expected or raw)


@pytest.mark.parametrize(
    ("record", "error"),
    [
        ({"size": ["t3.micro"], "count": 1}, "Name: required"),
        ({"name": "", "size": ["t3.micro"], "count": 1}, "Name: required"),
        ({"name": "a", "size": ["huge"], "count": 1}, "Size: must be one of"),
        ({"name": "a", "size": ["t3.micro"], "count": "many"}, "Count: must be a num"),
        ({"name": "a\x00", "size": ["t3.micro"], "count": 1}, "Name: must be text"),
        ({"name": "a", "size": [], "count": 1, "comment": "x"}, "comment: not a field"),
    ],
)
def test_wrong_values_are_named(record: dict[str, Any], error: str) -> None:
    _values, errors = collected_values(
        json.dumps({"values": {"record": record}}), FIELDS
    )
    assert [e for e in errors if e.startswith(error)], errors


def test_dates_and_booleans() -> None:
    fields = [
        DataField(key="day", label="Day", type=DataFieldType.date),
        DataField(key="ok", label="OK", type=DataFieldType.boolean),
    ]

    def read(day: Any, ok: Any) -> tuple[dict[str, Any], list[str]]:
        record = {"record": {"day": day, "ok": ok}}
        return collected_values(json.dumps({"values": record}), fields)

    assert read("2026-12-23T00:00", ["false"]) == (
        {"day": "2026-12-23", "ok": False},
        [],
    )
    assert len(read("23/12/2026", "maybe")[1]) == 2


def test_a_form_left_untouched() -> None:
    """It submits no record at all: fine unless a field is required."""
    comment = DataField(key="comment", label="Comment", required=False)
    flag = DataField(key="ok", label="OK", type=DataFieldType.boolean)
    blank = '{"values": {}}'
    assert collected_values(blank, [comment]) == ({}, [])
    # A box nobody ticked says no, required or not.
    assert collected_values(blank, [comment, flag]) == ({"ok": False}, [])
    assert collected_values('{"values": {"record": 1}}', [comment])[1]


@pytest.mark.parametrize("content", ["nope", "[]", '{"values": {}}', "{}"])
def test_an_answer_without_data_is_refused(content: str) -> None:
    assert collected_values(content, FIELDS)[1]


# ---------- collecting ----------


async def test_several_people_complete_one_record(runner_env: Env) -> None:
    """A requester, an approver and a worker each fill in their own fields."""
    client, engine, _runner, _registry = runner_env
    await seed_users(engine, ("dan", "erin"), roles=())
    schema = await _schema(client)
    execution, tasks = await _run(
        client,
        *(
            {"dataSchemaId": schema["id"], "dataFieldKeys": keys}
            for keys in (REQUESTED, ["comment"], ["instance_id"])
        ),
    )
    ctx = _ctx(execution)
    await _collect(
        runner_env,
        execution,
        tasks[0]["id"],
        "f0",
        name="web",
        size="t3.micro",
        count=2,
    )
    for task, user, record in (
        (tasks[1], "dan", {"comment": "fine"}),
        (tasks[2], "erin", {"instance_id": "i-0abc"}),
    ):
        assert "error" not in await update_workflow_task(
            task["id"], ctx, status="in_progress"
        )
        listed = (await list_workflow_tasks(ctx))["tasks"]
        described = next(t for t in listed if t["id"] == task["id"])["data_schema"]
        assert described["record"]["name"] == "web"
        assert [f["key"] for f in described["fields"]] == list(record)

        call_id = f"f-{user}"
        asked = await request_input("Please", ctx, assignee=user)
        assert "error" not in asked, asked
        # The request has to be pending as the turn settles, as in a real turn.
        await _draw(
            runner_env, execution, (call_id, _form(f"record_{task['id']}", *record))
        )
        row = await _session(engine, execution["sessionId"])
        assert row.status is ExecutionSessionStatus.waiting_for_answer
        assert_ok(
            await client.post(
                _input_url(execution),
                json=_answer(call_id, **record),
                headers={"X-User-Id": user, "X-User-Roles": ""},
            ),
            status=202,
        )
        assert "error" not in await update_workflow_task(
            task["id"], ctx, status="completed"
        )

    (row,) = await _records(client, schema["id"])
    assert row["data"] == {
        "name": "web",
        "size": "t3.micro",
        "count": 2,
        "comment": "fine",
        "instance_id": "i-0abc",
    }
    assert {k: s["userId"] for k, s in row["sources"].items()} == {
        **dict.fromkeys(REQUESTED, execution["initiatorId"]),
        "comment": "dan",
        "instance_id": "erin",
    }
    # Whoever was asked for input reads the record like the run; others do not.
    for user, count in (("dan", 1), ("bob", 0)):
        headers = {"X-User-Id": user, "X-User-Roles": ""}
        rows = assert_ok(
            await client.get(RECORDS, params={"schema": schema["id"]}, headers=headers)
        )
        assert len(rows) == count
        one = await client.get(f"{RECORDS}/{row['id']}", headers=headers)
        assert one.status_code == (200 if count else 404)


async def test_a_tool_s_result_and_the_time_are_filled_in_by_the_server(
    runner_env: Env,
) -> None:
    """A requester's form stamps the time; the launching task needs nobody."""
    client = runner_env[0]
    fields = [
        EC2_FIELDS[0],
        {
            "key": "requested_at",
            "label": "Requested",
            "type": "datetime",
            "filledBy": "submission_time",
        },
        {"key": "instance_id", "label": "Instance ID", "filledBy": "tool"},
        {
            "key": "launched_at",
            "label": "Launched",
            "type": "datetime",
            "filledBy": "submission_time",
        },
    ]
    schema = assert_ok(
        await client.post(SCHEMAS, json={"name": "auto", "fields": fields}), status=201
    )
    execution, (ask, launch) = await _run(
        client,
        {"dataSchemaId": schema["id"], "dataFieldKeys": ["name", "requested_at"]},
        {"dataSchemaId": schema["id"], "dataFieldKeys": ["instance_id", "launched_at"]},
    )
    await _collect(runner_env, execution, ask["id"], "f0", name="web")
    (row,) = await _records(client, schema["id"])
    assert row["data"].keys() == {"name", "requested_at"}

    ctx = _ctx(execution)
    earlier = _tool_events(("s1", _launched("i-of-another-task")))
    for event in earlier:
        event.timestamp -= 60
    ctx.session.events = earlier
    place = {"instance_id": "/content/0/Instances/0/InstanceId"}
    early = await record_tool_result(launch["id"], "s1", "launch", place, ctx)
    assert "error" in early
    await update_workflow_task(launch["id"], ctx, status="in_progress")
    # The call was made for a task before this one.
    stale = await record_tool_result(launch["id"], "s1", "launch", place, ctx)
    assert "since the task started" in stale["error"]
    ctx.session.events = _tool_events(("s1", _launched("i-0abc")))
    refused = await update_workflow_task(launch["id"], ctx, status="completed")
    assert "record_tool_result" in refused["error"]
    # Another task's field is not this one's to fill in.
    assert "error" in await record_tool_result(
        launch["id"], "s1", "launch", {"name": "/content/0"}, ctx
    )
    assert await record_tool_result(launch["id"], "s1", "launch", place, ctx) == {
        "recorded": {"instance_id": "i-0abc"}
    }
    assert "error" not in await update_workflow_task(
        launch["id"], ctx, status="completed"
    )

    (row,) = await _records(client, schema["id"])
    assert row["data"]["name"] == "web"
    assert row["data"]["instance_id"] == "i-0abc"
    assert row["data"]["launched_at"].endswith("Z")
    assert row["sources"]["instance_id"]["toolName"] == "launch"
    assert row["sources"]["name"]["toolName"] is None


async def test_a_time_is_stored_when_the_task_collects_nothing_else(
    runner_env: Env,
) -> None:
    client = runner_env[0]
    field = {
        "key": "approved_at",
        "label": "Approved",
        "type": "datetime",
        "filledBy": "submission_time",
    }
    schema = assert_ok(
        await client.post(SCHEMAS, json={"name": "t", "fields": [field]}), status=201
    )
    execution, tasks = await _run(client, *[{"dataSchemaId": schema["id"]}] * 2)
    ctx = _ctx(execution)
    stored: list[Any] = []
    for task in tasks:
        await update_workflow_task(task["id"], ctx, status="in_progress")
        assert await _records(client, schema["id"]) == stored
        done = await update_workflow_task(task["id"], ctx, status="completed")
        assert "error" not in done, done
        # The second task leaves the time the first one stored.
        stored = stored or await _records(client, schema["id"])
        assert await _records(client, schema["id"]) == stored
    assert stored[0]["data"]["approved_at"].endswith("Z")


async def test_a_form_stores_nothing_for_a_task_that_is_not_open(
    runner_env: Env,
) -> None:
    """Neither one that kept failing its check, nor one whose task has ended."""
    client, engine, _runner, _registry = runner_env
    schema = await _schema(client)
    execution, (first, second) = await _run(
        client,
        *({"dataSchemaId": schema["id"], "dataFieldKeys": [k]} for k in REQUESTED[::2]),
    )
    await _collect(runner_env, execution, first["id"], "f0", name="web")
    ctx = _ctx(execution)
    await update_workflow_task(second["id"], ctx, status="in_progress")
    form = _form(f"record_{first['id']}", "name")
    await _draw(
        runner_env,
        execution,
        *((f"bad-{i}", form) for i in range(MAX_FORM_REWRITES + 1)),
    )
    row = await _session(engine, execution["sessionId"])
    (open_form,) = row.waiting_on
    assert open_form["task_id"] == first["id"]
    assert_ok(
        await client.post(
            _input_url(execution),
            json=_answer(open_form["tool_call_id"], name="overwritten"),
            headers={"X-User-Id": execution["initiatorId"]},
        ),
        status=202,
    )
    (record,) = await _records(client, schema["id"])
    assert record["data"] == {"name": "web"}


async def test_a_run_keeps_one_record_per_schema(runner_env: Env) -> None:
    client = runner_env[0]
    first, second = await _schema(client, "A"), await _schema(client, "B")
    execution, tasks = await _run(
        client,
        *(
            {"dataSchemaId": s["id"], "dataFieldKeys": ["name"]}
            for s in (first, second)
        ),
    )
    for index, task in enumerate(tasks):
        await _collect(runner_env, execution, task["id"], f"f{index}", name=f"n{index}")
    assert [r["data"] for r in await _records(client, first["id"])] == [{"name": "n0"}]
    assert [r["data"] for r in await _records(client, second["id"])] == [{"name": "n1"}]


async def test_a_wrong_value_is_refused_and_can_be_corrected(runner_env: Env) -> None:
    client, engine, _runner, _registry = runner_env
    schema = await _schema(client)
    execution, (task,) = await _run(
        client, {"dataSchemaId": schema["id"], "dataFieldKeys": ["count"]}
    )
    ctx = _ctx(execution)
    await update_workflow_task(task["id"], ctx, status="in_progress")
    refused = await update_workflow_task(task["id"], ctx, status="completed")
    assert "has not been submitted" in refused["error"]
    initiator = {"X-User-Id": execution["initiatorId"]}
    assert_err(
        await client.patch(
            f"/api/v1/workflow-tasks/{task['id']}",
            json={"status": "completed"},
            headers=initiator,
        ),
        "INVALID_DATA_RECORD",
        422,
    )
    await _draw(runner_env, execution, ("f1", _form(f"record_{task['id']}", "count")))
    url = _input_url(execution)
    for record in ({"count": "many"}, {"count": 1, "name": "smuggled"}):
        assert_err(
            await client.post(url, json=_answer("f1", **record), headers=initiator),
            "INVALID_DATA_RECORD",
            422,
        )
    assert await _records(client, schema["id"]) == []
    row = await _session(engine, execution["sessionId"])
    assert row.status is ExecutionSessionStatus.waiting_for_input

    good = _answer("f1", count="3")
    assert_ok(await client.post(url, json=good, headers=initiator), status=202)
    # Submitted twice: the session is busy, and nothing of it is stored.
    again = await client.post(url, json=_answer("f1", count="9"), headers=initiator)
    assert_err(again, "SESSION_RUN_IN_PROGRESS", 409)
    assert [r["data"] for r in await _records(client, schema["id"])] == [{"count": 3}]


async def test_the_agent_rewrites_a_form_that_misses_a_field(runner_env: Env) -> None:
    client, engine, _runner, _registry = runner_env
    schema = await _schema(client)
    execution, (task,) = await _run(
        client, {"dataSchemaId": schema["id"], "dataFieldKeys": ["name", "count"]}
    )
    await update_workflow_task(task["id"], _ctx(execution), status="in_progress")
    surface = f"record_{task['id']}"
    agent = await _draw(
        runner_env,
        execution,
        ("bad", _form(surface, "name")),
        ("foreign", _form("record_someone-elses", "name", "count")),
        ("good", _form(surface, "name", "count")),
    )
    assert "/record/count" in str(agent.inputs[1].messages[-1].content)
    assert "only for" in str(agent.inputs[2].messages[-1].content)
    row = await _session(engine, execution["sessionId"])
    assert [(c["tool_call_id"], c["task_id"]) for c in row.waiting_on] == [
        ("good", task["id"])
    ]


async def test_an_ordinary_form_stores_nothing(runner_env: Env) -> None:
    """Only the drawn call says what a form collects, not what is submitted."""
    client = runner_env[0]
    schema = await _schema(client)
    execution, (task,) = await _run(client, {"dataSchemaId": schema["id"]})
    await update_workflow_task(task["id"], _ctx(execution), status="in_progress")
    await _draw(runner_env, execution, ("f1", _form("other", "name")))
    answer = _answer("f1", name="x")
    content = json.loads(answer["a2uiAction"]["content"])
    answer["a2uiAction"]["content"] = json.dumps(
        {**content, "surfaceId": f"record_{task['id']}"}
    )
    assert_ok(
        await client.post(
            _input_url(execution),
            json=answer,
            headers={"X-User-Id": execution["initiatorId"]},
        ),
        status=202,
    )
    assert await _records(client, schema["id"]) == []


async def test_records_are_filtered_by_value_and_leave_out_drafts(
    runner_env: Env,
) -> None:
    client = runner_env[0]
    schema = await _schema(client)
    step = {"dataSchemaId": schema["id"], "dataFieldKeys": REQUESTED}
    for index, (name, size, publish) in enumerate(
        [("Web", "t3.micro", True), ("db", "m7i.large", True), ("x", "t3.micro", False)]
    ):
        execution, (task,) = await _run(client, step, publish=publish)
        await _collect(
            runner_env,
            execution,
            task["id"],
            f"f{index}",
            name=name,
            size=size,
            count=1,
        )

    async def names(*q: str, **params: Any) -> list[str]:
        rows = await _records(client, schema["id"], q=list(q), **params)
        return [r["data"]["name"] for r in rows]

    assert await names() == ["db", "Web"]
    assert await names(s="createdAt") == ["Web", "db"]
    assert await names(limit=1, offset=1) == ["Web"]
    assert await names("data.name:like:we") == ["Web"]
    assert await names("data.size:eq:m7i.large") == ["db"]
    assert await names("data.size:in:m7i.large,t3.micro") == ["db", "Web"]
    for bad in (
        "data.count:eq:1",
        "data.size:like:t3",
        "data.zz:eq:1",
        "data.name:gt:a",
    ):
        response = await client.get(
            RECORDS, params={"schema": schema["id"], "q": bad}, headers=ADMIN
        )
        assert_err(response, "INVALID_QUERY", 400)
    missing = await client.get(RECORDS, params={"schema": "missing"}, headers=ADMIN)
    assert_err(missing, "NOT_FOUND", 404)


# ---------- branches submitting at once ----------


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
async def test_branches_submitting_at_once_keep_each_other_s_values(
    dialect: str, tmp_path: Path
) -> None:
    if dialect == "postgresql":
        if pg_url() is None:
            pytest.skip("no PostgreSQL test database is configured")
        engine = await make_postgres_engine()
    else:
        engine = await make_sqlite_file_engine(tmp_path / "race.db")
    try:
        await seed_users(engine, ("alice",))
        audit: dict[str, Any] = {
            "tenant_id": DEFAULT_TEST_TENANT_ID,
            "created_by": "alice",
            "updated_by": "alice",
        }
        async with AsyncSession(engine) as db:
            schema = DataSchema(name="s", field_defs=[], **audit)
            execution = WorkflowExecution(
                session_id="s1",
                name="run",
                agent_skill_id="k",
                agent_skill_name="k",
                agent_skill_repo_url="u",
                agent_skill_repo_path="p",
                initiator_id="alice",
                **audit,
            )
            ids = (execution.id, schema.id)
            db.add_all([schema, execution])
            await db.commit()

        async def submit(key: str) -> None:
            async with AsyncSession(engine) as db:
                await SqlDataRecordRepository(
                    db, tenant_id=DEFAULT_TEST_TENANT_ID
                ).merge(
                    *ids,
                    task_id=key,
                    values={key: key},
                    user_id="alice",
                )
                await db.commit()

        keys = [f"k{i}" for i in range(6)]
        await asyncio.gather(*(submit(k) for k in keys))
        async with AsyncSession(engine) as db:
            (record,) = (await db.exec(select(DataRecord))).all()
            assert sorted(record.data) == sorted(record.sources) == keys
    finally:
        await engine.dispose()
