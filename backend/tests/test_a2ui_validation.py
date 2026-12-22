"""The server's verdict on ``render_a2ui`` forms agrees with the browser's.

``a2ui_forms.json`` is shared with ``frontend/src/lib/a2uiForms.test.ts``, which
runs the same forms through the browser's A2UI middleware and renderer.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from infrastructure import a2ui_validation
from infrastructure.a2ui_validation import form_rejection

_FORMS = json.loads(
    Path(__file__).with_name("a2ui_forms.json").read_text(encoding="utf-8")
)


def _arguments(components: Any) -> str:
    return json.dumps(
        {"surfaceId": "s", "components": components, "data": _FORMS["data"]}
    )


@pytest.mark.parametrize("name", _FORMS["valid"])
def test_a_form_the_browser_draws_is_accepted(name: str) -> None:
    assert form_rejection(_arguments(_FORMS["valid"][name])) is None


@pytest.mark.parametrize("name", _FORMS["invalid"])
def test_a_form_the_browser_cannot_draw_is_rejected(name: str) -> None:
    assert form_rejection(_arguments(_FORMS["invalid"][name]))


def test_an_absolute_path_given_to_a_tool_is_no_binding() -> None:
    """Not among the shared forms: the general chat's middleware refuses it.

    Forms call tools only in a workflow session, which has no such middleware.
    """
    form = json.loads(json.dumps(_FORMS["valid"]["options from a tool"]))
    form[1]["optionsFrom"]["args"]["arguments"] = {"path": "/data"}
    assert form_rejection(_arguments(form)) is None


@pytest.mark.parametrize("arguments", ["", '{"surfaceId": "s"', "[]", "{}"])
def test_arguments_that_describe_no_surface_are_rejected(arguments: str) -> None:
    assert form_rejection(arguments)


def test_a_fault_in_the_validator_does_not_reject_the_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A form nobody could judge is left for the user, not rewritten for nothing."""

    def broken() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(a2ui_validation, "_catalog", broken)
    assert form_rejection(_arguments(_FORMS["valid"]["text"])) is None
