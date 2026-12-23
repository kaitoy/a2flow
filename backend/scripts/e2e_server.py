"""Run the backend with a scripted LLM, for the browser end-to-end suite in ``e2e/``.

Usage (from ``backend/``, with ``SYSTEM_DEFAULT_LLM_MODEL=e2e-fake``)::

    uv run python -m scripts.e2e_server

The suite needs agents that behave the same on every run and cost nothing.
:class:`E2eFakeLlm` is that agent. It is registered with ADK's
:class:`LLMRegistry` under the name ``e2e-fake`` before the app is imported, and
:func:`infrastructure.agent.resolve_model` hands any name without the
``litellm:`` prefix to that registry, so every agent and the summarizer reach it
without a line of production code knowing it exists.

It plays one of two scripts, each a two-task workflow -- a task that asks for
approval, then a task that calls one MCP tool:

* **The demo AWS launch** (the default): the demo data's ``aws___call_aws``
  tool, approval by the Demo Approvers group. The walkthrough test runs it as a
  draft with the seeded tool mocks.
* **A scenario** named by a marker ``[e2e:{...}]`` anywhere in the request: a
  JSON object whose ``server`` is a script MCP server exposing ``echo`` and
  whose ``approvers`` is a user group. A test puts the marker in the prompt it
  generates the workflow with; the summarizer repeats it in the prompt it
  writes, so the run's agent finds it too. With ``"fail": true`` the design
  turn ends without registering anything, so the generation fails. With
  ``"ask"``, a user group, the first task asks that group for a note
  before it asks for approval; a refusal ends the run with the reason. With
  ``"check": true`` it asks the initiator for a host name instead, on a form
  that checks it with the server's ``find_hosts`` tool. With ``"collect"``, a
  data schema with the fields ``name``, ``size`` (a choice), ``requested_at`` (a
  submission time), ``comment``, ``instance_id`` and ``echoed`` (a tool's result),
  the workflow is four other tasks: the initiator enters the first two fields,
  the approvers' group the comment, and ``worker``, another user group, the
  instance id; the last task calls ``echo`` and records what it answered.

The script is stateless: each call reads which agent is asking from the tools
it was given, and how far it has got from the function responses already in the
request. When an approval is really pending (not mocked), the run shows it with
``render_approval`` and so pauses until the approver decides; the decision
arrives as that call's result.
"""

import json
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

import dotenv
import uvicorn
from google.adk.models import BaseLlm, LLMRegistry
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

import config
from infrastructure.demo_data import DEMO_APPROVERS_GROUP_ID, DEMO_MCP_SERVER_ID

#: Title of the first task template, which asks for approval.
APPROVE_TITLE = "Request approval"
#: Title of the request for input a scenario's ``ask`` makes.
ASK_TITLE = "Write a note"
#: The tasks of a scenario that collects data, and the fields each one collects.
COLLECT_TASKS = {
    "Request an instance": ["name", "size", "requested_at"],
    "Comment on it": ["comment"],
    "Report the result": ["instance_id"],
    "Echo it": ["echoed"],
}
#: Finds a scenario marker, ``[e2e:{...}]``, in any text of a request.
_MARKER = re.compile(r"\[e2e:(\{[^}]*\})\]")


@dataclass(frozen=True)
class Plan:
    """What a script's workflow does: one approval, then one tool call.

    Attributes:
        tool_title: Title of the task that calls the tool.
        server_id: The MCP server the tool belongs to.
        tool: The tool's name.
        arguments: The arguments the tool is called with.
        approvers: The user group asked for approval.
        final_text: The run's closing message; the e2e tests wait for it.
        summary: What the summarizer answers with.
        fail: Whether the design turn should end without registering templates.
        ask: The user group asked for input first, or empty to ask nobody.
        check: Whether the initiator is asked for a host name a tool checks.
        collect: The data schema the tasks collect data for, or empty.
        worker: The user group that enters the last of that data.
        declare_arguments: Whether the approval names the tool's arguments. The
            demo's mocked approval is recorded nowhere, so it declares none.
    """

    tool_title: str
    server_id: str
    tool: str
    arguments: dict[str, Any]
    approvers: str
    final_text: str
    summary: str
    fail: bool = False
    ask: str = ""
    check: bool = False
    collect: str = ""
    worker: str = ""
    declare_arguments: bool = True


#: The demo AWS EC2 launch. The command never reaches AWS: the run is mocked.
AWS_PLAN = Plan(
    tool_title="Launch instance",
    server_id=DEMO_MCP_SERVER_ID,
    tool="aws___call_aws",
    arguments={
        "cli_command": "aws ec2 run-instances --image-id ami-e2e --instance-type t4g.nano"
    },
    approvers=DEMO_APPROVERS_GROUP_ID,
    final_text="Launched the EC2 instance.",
    summary="Request approval, then launch an EC2 instance.",
    declare_arguments=False,
)

#: The text a scenario's ``echo`` call sends, and so what its approval authorizes.
ECHO_TEXT = "hello from the e2e run"


def _scenario_plan(marker: str) -> Plan:
    """Build the plan a scenario marker describes."""
    scenario = json.loads(marker)
    return Plan(
        tool_title="Echo the text",
        server_id=scenario.get("server", ""),
        tool="echo",
        arguments={"text": ECHO_TEXT},
        approvers=scenario.get("approvers", ""),
        final_text="Echoed the text.",
        summary=f"Request approval, then echo the text. [e2e:{marker}]",
        fail=bool(scenario.get("fail")),
        ask=scenario.get("ask", ""),
        check=bool(scenario.get("check")),
        collect=scenario.get("collect", ""),
        worker=scenario.get("worker", ""),
    )


def _plan(llm_request: LlmRequest) -> Plan:
    """Return the scenario's plan if the request carries a marker, else the AWS one."""
    texts = [
        part.text
        for content in llm_request.contents
        for part in content.parts or []
        if part.text
    ]
    if llm_request.config is not None and llm_request.config.system_instruction:
        texts.append(str(llm_request.config.system_instruction))
    for text in texts:
        if match := _MARKER.search(text):
            return _scenario_plan(match.group(1))
    return AWS_PLAN


def _call(name: str, args: dict[str, Any]) -> types.Part:
    """Build a function-call part."""
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def _text(text: str) -> types.Part:
    """Build a text part, which ends the agent's turn."""
    return types.Part(text=text)


def _responses(llm_request: LlmRequest) -> list[tuple[str, dict[str, Any]]]:
    """Return every function response in the request as ``(name, response)``, oldest first."""
    return [
        (part.function_response.name or "", part.function_response.response or {})
        for content in llm_request.contents
        for part in content.parts or []
        if part.function_response is not None
    ]


def _design_step(responses: list[tuple[str, dict[str, Any]]], plan: Plan) -> types.Part:
    """Register the two task templates once, then finish the design turn."""
    if plan.fail:
        return _text("E2E fake LLM: registering nothing, as the scenario asks.")
    if not any(name == "register_task_templates" for name, _ in responses):
        if plan.collect:
            titles = list(COLLECT_TASKS)
            return _call(
                "register_task_templates",
                {
                    "tasks": [
                        {
                            "key": title,
                            "title": title,
                            "depends_on": titles[max(i - 1, 0) : i],
                            "data_schema_id": plan.collect,
                            "data_field_keys": COLLECT_TASKS[title],
                            "tools": [
                                {"server_id": plan.server_id, "tool_name": plan.tool}
                            ]
                            if title == "Echo it"
                            else [],
                        }
                        for i, title in enumerate(titles)
                    ]
                },
            )
        return _call(
            "register_task_templates",
            {
                "tasks": [
                    {
                        "key": "approve",
                        "title": APPROVE_TITLE,
                        "tools": [
                            {
                                "server_id": plan.server_id,
                                "tool_name": "find_hosts",
                                "requires_input_approval": False,
                                "callable_from_forms": True,
                            }
                        ]
                        if plan.check
                        else [],
                    },
                    {
                        "key": "tool",
                        "title": plan.tool_title,
                        "depends_on": ["approve"],
                        "tools": [
                            {"server_id": plan.server_id, "tool_name": plan.tool}
                        ],
                    },
                ]
            },
        )
    return _text("Registered the task templates.")


def _form(
    surface_id: str,
    field: str,
    label: str,
    submit_label: str,
    **checked: Any,
) -> types.Part:
    """Draw a form of one text field and a submit button.

    Args:
        surface_id: The form's surface.
        field: The field's id, and its key in the answer.
        label: The field's label.
        submit_label: The button's text.
        **checked: Properties added to both, such as ``@checks``.

    Returns:
        The ``render_a2ui`` call.
    """
    return _call(
        "render_a2ui",
        {
            "surfaceId": surface_id,
            "components": [
                {"id": "root", "component": "Column", "children": [field, "submit"]},
                {
                    "id": field,
                    "component": "TextField",
                    "label": label,
                    "value": {"@path": f"/{field}"},
                    **checked,
                },
                {
                    "id": "submit",
                    "component": "Button",
                    "child": "submit_label",
                    "variant": "primary",
                    "action": {"event": {"name": "submit", "context": {}}},
                    **checked,
                },
                {"id": "submit_label", "component": "Text", "text": submit_label},
            ],
            "data": {field: ""},
        },
    )


def _ask_steps(group_id: str) -> list[types.Part]:
    """Ask a user group for a note: the request, then the form it is answered on."""
    return [
        _call("request_input", {"title": ASK_TITLE, "assignee_group_id": group_id}),
        _form("ask", "note", "Note", "Submit note"),
    ]


def _check_step(server_id: str) -> types.Part:
    """Ask the initiator for a host name that ``find_hosts`` must not know."""
    checks = [
        {
            "condition": {
                "@call": "checkWithTool",
                "args": {
                    "serverId": server_id,
                    "toolName": "find_hosts",
                    "arguments": {"name": {"@path": "/host"}},
                    "validWhen": "falsy",
                },
            },
            "message": "This host name is taken",
        }
    ]
    return _form("check", "host", "Host name", "Submit", **{"@checks": checks})


def _record_form(task: dict[str, Any]) -> types.Part:
    """Draw the form collecting a task's data, from what the task says of it."""
    fields = task["data_schema"]["fields"]
    inputs = [
        {
            "id": field["key"],
            "label": field["label"],
            "value": {"@path": f"/record/{field['key']}"},
            **(
                {
                    "component": "ChoicePicker",
                    "variant": "mutuallyExclusive",
                    "options": [{"label": o, "value": o} for o in field["options"]],
                }
                if field["type"] == "choice"
                else {"component": "TextField"}
            ),
        }
        for field in fields
        if field["filled_by"] == "form"
    ]
    return _call(
        "render_a2ui",
        {
            "surfaceId": f"record_{task['id']}",
            "components": [
                {
                    "id": "root",
                    "component": "Column",
                    "children": [*(i["id"] for i in inputs), "submit"],
                },
                *inputs,
                {
                    "id": "submit",
                    "component": "Button",
                    "child": "submit_label",
                    "variant": "primary",
                    "action": {"event": {"name": "submit", "context": {}}},
                },
                {"id": "submit_label", "component": "Text", "text": "Submit"},
            ],
        },
    )


def _collect_script(tasks: list[dict[str, Any]], plan: Plan) -> list[types.Part]:
    """Work the tasks that collect data: three with a form, one with a tool."""
    by_title = {task["title"]: task for task in tasks}
    script = []
    for title, group in zip(
        COLLECT_TASKS, ("", plan.approvers, plan.worker, None), strict=True
    ):
        task = by_title[title]
        script += [
            _call(
                "update_workflow_task", {"task_id": task["id"], "status": "in_progress"}
            ),
            *(
                [_call("request_input", {"title": title, "assignee_group_id": group})]
                if group
                else []
            ),
            *(
                [_record_form(task)]
                if group is not None
                else [
                    _call(
                        "call_mcp_tool",
                        {
                            "server_id": plan.server_id,
                            "tool_name": plan.tool,
                            "arguments": plan.arguments,
                        },
                    ),
                    _call(
                        "record_tool_result",
                        {
                            "task_id": task["id"],
                            "server_id": plan.server_id,
                            "tool_name": plan.tool,
                            "fields": {"echoed": "/content/0"},
                        },
                    ),
                ]
            ),
            _call(
                "update_workflow_task", {"task_id": task["id"], "status": "completed"}
            ),
        ]
    return script


def _execution_step(
    responses: list[tuple[str, dict[str, Any]]], plan: Plan
) -> types.Part:
    """Work both tasks through to ``completed``, one tool call per model call.

    The first call lists the tasks to learn their ids. Every later call counts
    the responses received since then to find its place in the script, and
    stops with a text reply naming the failure if a tool answered with an error.
    A real (unmocked) approval is shown with ``render_approval``, which pauses
    the run; a decision other than ``approved`` ends it with a text reply.
    """
    names = [name for name, _ in responses]
    if "list_workflow_tasks" not in names:
        return _call("list_workflow_tasks", {})
    start = names.index("list_workflow_tasks")
    done = responses[start + 1 :]
    for name, response in done:
        if "error" in response:
            return _text(f"E2E fake LLM stopped: {name} returned {response}")
        if name == "render_approval" and "approved" not in json.dumps(response):
            return _text(f"The approval was not granted: {response}")
        if name == "render_a2ui" and response.get("status") == "declined":
            return _text(f"Nobody could answer: {response.get('reason')}")

    if plan.collect:
        steps = _collect_script(responses[start][1]["tasks"], plan)
        return steps[len(done)] if len(done) < len(steps) else _text(plan.final_text)

    ids = {task["title"]: task["id"] for task in responses[start][1]["tasks"]}
    approve, tool = ids[APPROVE_TITLE], ids[plan.tool_title]
    script = [
        _call("update_workflow_task", {"task_id": approve, "status": "in_progress"}),
        *(_ask_steps(plan.ask) if plan.ask else []),
        *([_check_step(plan.server_id)] if plan.check else []),
        _call(
            "request_approval",
            {
                "title": "Approve the e2e run",
                "workflow_task_id": approve,
                "approver_group_id": plan.approvers,
                "approved_calls": [
                    {
                        "mcp_server_id": plan.server_id,
                        "tool_name": plan.tool,
                        "arguments": {k: {"eq": v} for k, v in plan.arguments.items()}
                        if plan.declare_arguments
                        else {},
                    }
                ],
            },
        ),
    ]
    requested = next((r for n, r in done if n == "request_approval"), None)
    if requested is not None and requested.get("status") == "pending":
        script.append(
            _call("render_approval", {"approvalId": requested["approval_id"]})
        )
    script += [
        _call("update_workflow_task", {"task_id": approve, "status": "completed"}),
        _call("update_workflow_task", {"task_id": tool, "status": "in_progress"}),
        _call(
            "call_mcp_tool",
            {
                "server_id": plan.server_id,
                "tool_name": plan.tool,
                "arguments": plan.arguments,
            },
        ),
        _call("update_workflow_task", {"task_id": tool, "status": "completed"}),
    ]
    return script[len(done)] if len(done) < len(script) else _text(plan.final_text)


class E2eFakeLlm(BaseLlm):
    """A scripted model that answers the design agent, the execution agent, and the summarizer."""

    @classmethod
    def supported_models(cls) -> list[str]:
        """Return the model-name patterns this class serves: just ``e2e-fake``."""
        return [r"e2e-fake"]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        """Yield the next scripted step for whichever agent is asking.

        Args:
            llm_request: The request ADK built; its tools tell the agents apart.
            stream: Ignored; the whole response is always yielded at once.

        Yields:
            A single model response holding one function call or one text part.
        """
        tools = llm_request.tools_dict
        responses = _responses(llm_request)
        plan = _plan(llm_request)
        if "register_task_templates" in tools:
            part = _design_step(responses, plan)
        elif "update_workflow_task" in tools:
            part = _execution_step(responses, plan)
        else:
            part = _text(plan.summary)
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def _ignore_dotenv() -> None:
    """Keep the developer's ``.env`` out of the run, so it sees only what ``e2e/start.sh`` sets.

    ``main`` loads ``backend/.env`` into the environment and :class:`config.Settings`
    reads it too, so on a developer's machine its SMTP credentials, API keys and
    the like would otherwise fill every setting ``start.sh`` leaves unset, and the
    run would differ from CI's, which has no ``.env``.
    """
    dotenv.load_dotenv = lambda *args, **kwargs: False
    config.Settings.model_config["env_file"] = None
    config.get_settings.cache_clear()


def main() -> None:
    """Register :class:`E2eFakeLlm` and serve the app on 127.0.0.1:8099."""
    _ignore_dotenv()
    LLMRegistry.register(E2eFakeLlm)
    uvicorn.run("main:app", host="127.0.0.1", port=8099)


if __name__ == "__main__":
    main()
