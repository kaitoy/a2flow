"""Tests for the one-shot design-transcript summarizer."""

from collections.abc import AsyncGenerator
from typing import Any

import pytest
from google.genai import types

from infrastructure import summarizer
from infrastructure.llm_settings import ResolvedLlm
from infrastructure.summarizer import (
    _TRANSCRIPT_MAX_CHARS,
    build_llm,
    describe_design_transcript,
    summarize_design_transcript,
)

#: The LLM the summaries are requested for; the fake replaces it.
_LLM = ResolvedLlm("gemini-helium")


class _FakeLlm:
    """Minimal ``BaseLlm`` stand-in capturing the request and yielding responses."""

    def __init__(self, texts: list[str | None]) -> None:
        self.texts = texts
        self.requests: list[Any] = []
        self.model = "fake-model"

    async def generate_content_async(
        self, llm_request: Any, stream: bool = False
    ) -> AsyncGenerator[Any, None]:
        self.requests.append(llm_request)
        for text in self.texts:
            content = (
                types.Content(role="model", parts=[types.Part(text=text)])
                if text is not None
                else None
            )
            yield type("Resp", (), {"content": content})()


async def test_summarize_concatenates_text_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm(["A workflow that ", "does the thing."])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    result = await summarize_design_transcript("User: do the thing", llm=_LLM)

    assert result == "A workflow that does the thing."
    prompt = llm.requests[0].contents[0].parts[0].text
    assert "User: do the thing" in prompt


async def test_summarize_truncates_to_max_chars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm(["x" * 5000])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    result = await summarize_design_transcript("t", llm=_LLM, max_chars=100)

    assert len(result) == 100


async def test_summarize_caps_the_transcript_it_sends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm(["ok"])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    await summarize_design_transcript("y" * (_TRANSCRIPT_MAX_CHARS + 10_000), llm=_LLM)

    prompt = llm.requests[0].contents[0].parts[0].text
    assert len(prompt) < _TRANSCRIPT_MAX_CHARS + 1_000


async def test_summarize_raises_on_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm([None])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    with pytest.raises(ValueError):
        await summarize_design_transcript("t", llm=_LLM)


async def test_describe_asks_for_a_requester_facing_blurb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm(["Builds your weekly report."])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    result = await describe_design_transcript("User: do the thing", llm=_LLM)

    assert result == "Builds your weekly report."
    prompt = llm.requests[0].contents[0].parts[0].text
    assert "User: do the thing" in prompt
    assert "people who will run it" in prompt


async def test_describe_truncates_to_max_chars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = _FakeLlm(["x" * 5000])
    monkeypatch.setattr(summarizer, "build_llm", lambda _llm: llm)

    assert len(await describe_design_transcript("t", llm=_LLM)) == 2000


def test_build_llm_uses_litellm_for_prefixed_models() -> None:
    """The ``litellm:`` prefix selects LiteLlm with the prefix stripped and
    pins reasoning_effort="none" + drop_params=True."""
    from google.adk.models.lite_llm import LiteLlm

    llm = build_llm(ResolvedLlm("litellm:openai/gpt-5.6-terra"))
    assert isinstance(llm, LiteLlm)
    assert llm.model == "openai/gpt-5.6-terra"
    assert llm._additional_args["reasoning_effort"] == "none"
    assert llm._additional_args["drop_params"] is True


@pytest.mark.parametrize(
    "model", ["litellm:anthropic/claude-sonnet-5-6", "litellm:openai/gpt-6.2-sol"]
)
def test_build_llm_leaves_thinking_default_for_non_gpt5_routes(model: str) -> None:
    """Only ``openai/gpt-5*`` routes get the reasoning_effort="none" pin;
    gpt-6 rejects "none", and other providers keep their own thinking
    default."""
    from google.adk.models.lite_llm import LiteLlm

    llm = build_llm(ResolvedLlm(model))
    assert isinstance(llm, LiteLlm)
    assert "reasoning_effort" not in llm._additional_args
    assert llm._additional_args["drop_params"] is True


@pytest.mark.parametrize(
    ("model", "drops"),
    [
        ("litellm:anthropic/claude-sonnet-5-6", True),
        ("litellm:bedrock/global.anthropic.claude-sonnet-5-6", True),
        ("litellm:anthropic/claude-haiku-4-5", False),
        ("litellm:openai/gpt-6.2-sol", False),
    ],
)
def test_build_llm_drops_mismatched_thinking_blocks(model: str, drops: bool) -> None:
    """Only the Claude models that check replayed thinking against what came
    before it are asked to drop what no longer fits, as after a release that
    rewords the prompt."""
    from google.adk.models.lite_llm import LiteLlm

    llm = build_llm(ResolvedLlm(model))
    assert isinstance(llm, LiteLlm)
    expected = {
        "type": "adaptive",
        "block_binding": {"prefix_mismatch_behavior": "drop_block"},
    }
    assert llm._additional_args.get("thinking") == (expected if drops else None)


def test_build_llm_uses_registry_for_bare_models() -> None:
    llm = build_llm(ResolvedLlm("gemini-helium"))
    assert llm.model == "gemini-helium"


def test_build_llm_passes_the_tenants_key() -> None:
    from google.adk.models.google_llm import Gemini

    llm = build_llm(ResolvedLlm("gemini-helium", api_key="g-key"))
    assert isinstance(llm, Gemini)
    assert llm.client_kwargs == {"api_key": "g-key"}
