"""Schemas for the tool calls a form makes by itself while a person fills it in.

A form the agent draws (a ``render_a2ui`` surface) may name an MCP tool to check
a value or to list the choices, with the A2UI functions ``checkWithTool`` and
``optionsFromTool``. The browser sends each as a :class:`FormCallCreate`; no turn
runs and the form stays open.
"""

from enum import StrEnum
from typing import Any

from pydantic.alias_generators import to_camel
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.constraints import ToolName

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)


class FormFunction(StrEnum):
    """What a form uses a tool's result for."""

    check = "checkWithTool"
    """Decide whether what the person entered is acceptable."""

    options = "optionsFromTool"
    """List what the person may choose."""


class ValidWhen(StrEnum):
    """How ``checkWithTool`` reads the tool's result."""

    truthy = "truthy"
    """Acceptable when the result is not null, false, zero, or empty."""

    falsy = "falsy"
    """Acceptable when it is null, false, zero, or empty."""


class FormCallCreate(SQLModel):
    """One tool call made by a form.

    Attributes:
        tool_call_id: The paused ``render_a2ui`` call the form came from.
        function: What the result is for.
        server_id: Id of the registered MCP server.
        tool_name: The tool on that server.
        arguments: The tool's arguments, with what the person entered filled in.
        select: JSON Pointer to the part of the result to use; all of it when
            omitted. One that leads nowhere counts as no usable answer.
        valid_when: For ``checkWithTool``, what makes the value acceptable.
        value_key: For ``optionsFromTool``, the field of each item to submit.
        label_key: For ``optionsFromTool``, the field of each item to show;
            ``value_key`` when omitted.
    """

    model_config = _alias_config
    tool_call_id: str = Field(min_length=1)
    function: FormFunction
    server_id: str = Field(min_length=1)
    tool_name: ToolName
    arguments: dict[str, Any] = {}
    select: str | None = Field(default=None, max_length=1000)
    valid_when: ValidWhen = ValidWhen.truthy
    value_key: str = Field(default="value", max_length=200)
    label_key: str | None = Field(default=None, max_length=200)


class FormOption(SQLModel):
    """One choice listed by ``optionsFromTool``."""

    label: str
    value: str


class FormCallResult(SQLModel):
    """What a form is told.

    Attributes:
        available: ``False`` when the tool gave no usable answer. The form then
            lets the person go on: it only helps them enter a value.
        valid: For ``checkWithTool``, whether the value is acceptable.
        options: For ``optionsFromTool``, the choices.
    """

    model_config = _alias_config
    available: bool
    valid: bool | None = None
    options: list[FormOption] | None = None
