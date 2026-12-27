"""Unit tests for CAPTCHA verification and domain exceptions."""

import json
import logging
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from dependencies.singletons import CaptchaVerifierDep, get_captcha_verifier
from infrastructure.captcha import (
    RECAPTCHA_SIGNUP_ACTION,
    CaptchaConfig,
    CaptchaProvider,
    CaptchaPublicConfig,
    CaptchaVerifier,
    RecaptchaMode,
    _public_ip,
)
from repositories.exceptions import CaptchaFailedError, CaptchaUnavailableError

_GLOBAL_IP = "93.184.216.34"


def _turnstile_config(**overrides: Any) -> CaptchaConfig:
    """Build a Turnstile :class:`CaptchaConfig` with optional overrides."""
    base: dict[str, Any] = {
        "provider": CaptchaProvider.turnstile,
        "site_key": "turnstile-site-key",
        "secret_key": "turnstile-secret-key",
    }
    base.update(overrides)
    return CaptchaConfig(**base)


def _hcaptcha_config(**overrides: Any) -> CaptchaConfig:
    """Build an hCaptcha :class:`CaptchaConfig` with optional overrides."""
    base: dict[str, Any] = {
        "provider": CaptchaProvider.hcaptcha,
        "site_key": "hcaptcha-site-key",
        "secret_key": "hcaptcha-secret-key",
    }
    base.update(overrides)
    return CaptchaConfig(**base)


def _recaptcha_config(**overrides: Any) -> CaptchaConfig:
    """Build a reCAPTCHA Enterprise :class:`CaptchaConfig` with optional overrides."""
    base: dict[str, Any] = {
        "provider": CaptchaProvider.recaptcha_enterprise,
        "site_key": "recaptcha-site-key",
        "secret_key": "gcp-api-secret-key",
        "project_id": "my-proj",
        "recaptcha_mode": RecaptchaMode.checkbox,
        "min_score": 0.5,
    }
    base.update(overrides)
    return CaptchaConfig(**base)


async def test_turnstile_success_and_global_ip_forwarded() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"success": True})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    await verifier.verify(
        _turnstile_config(),
        "user-token-123",
        remote_ip=_GLOBAL_IP,
    )

    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert str(req.url) == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    assert json.loads(req.content) == {
        "secret": "turnstile-secret-key",
        "response": "user-token-123",
        "remoteip": _GLOBAL_IP,
    }


async def test_turnstile_rejected_raises_captcha_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"success": False, "error-codes": ["invalid-input-response"]},
        )

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError) as exc_info,
    ):
        await verifier.verify(_turnstile_config(), "bad-token")

    assert exc_info.value.code == "CAPTCHA_FAILED"
    assert exc_info.value.http_status == 422
    assert "turnstile" in caplog.text
    assert "error-codes" in caplog.text
    assert "invalid-input-response" in caplog.text
    assert "bad-token" not in caplog.text
    assert "turnstile-secret-key" not in caplog.text


@pytest.mark.parametrize(
    "remote_ip",
    ["127.0.0.1", "172.18.0.2", "::1", "not-an-ip", None],
)
async def test_non_global_ips_are_omitted(remote_ip: str | None) -> None:
    requests_seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(request)
        if "recaptchaenterprise.googleapis.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "tokenProperties": {
                        "valid": True,
                        "action": RECAPTCHA_SIGNUP_ACTION,
                    }
                },
            )
        return httpx.Response(200, json={"success": True})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))

    await verifier.verify(_turnstile_config(), "tok", remote_ip=remote_ip)
    turnstile_body = json.loads(requests_seen[-1].content)
    assert "remoteip" not in turnstile_body

    await verifier.verify(_hcaptcha_config(), "tok", remote_ip=remote_ip)
    hcaptcha_form = parse_qs(requests_seen[-1].content.decode("utf-8"))
    assert "remoteip" not in hcaptcha_form

    await verifier.verify(_recaptcha_config(), "tok", remote_ip=remote_ip)
    recaptcha_body = json.loads(requests_seen[-1].content)
    assert "userIpAddress" not in recaptcha_body["event"]


async def test_hcaptcha_sends_form_encoded_with_sitekey_and_verifies(
    caplog: pytest.LogCaptureFixture,
) -> None:
    captured: list[httpx.Request] = []
    should_succeed = True

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if should_succeed:
            return httpx.Response(200, json={"success": True})
        return httpx.Response(
            200,
            json={
                "success": False,
                "error-codes": ["invalid-or-already-seen-response"],
            },
        )

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    await verifier.verify(
        _hcaptcha_config(),
        "hcap-token",
        remote_ip=_GLOBAL_IP,
    )

    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert str(req.url) == "https://api.hcaptcha.com/siteverify"
    assert req.headers["content-type"].startswith("application/x-www-form-urlencoded")
    assert parse_qs(req.content.decode("utf-8")) == {
        "secret": ["hcaptcha-secret-key"],
        "response": ["hcap-token"],
        "sitekey": ["hcaptcha-site-key"],
        "remoteip": [_GLOBAL_IP],
    }

    should_succeed = False
    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError),
    ):
        await verifier.verify(_hcaptcha_config(), "hcap-token")
    assert "hcaptcha" in caplog.text
    assert "invalid-or-already-seen-response" in caplog.text
    assert "hcap-token" not in caplog.text
    assert "hcaptcha-secret-key" not in caplog.text


async def test_recaptcha_enterprise_checkbox_passes_valid_action_and_uses_header_key() -> (
    None
):
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "tokenProperties": {"valid": True, "action": RECAPTCHA_SIGNUP_ACTION},
                "riskAnalysis": {"score": 0.3},
            },
        )

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    await verifier.verify(
        _recaptcha_config(recaptcha_mode=RecaptchaMode.checkbox),
        "recap-token",
        remote_ip=_GLOBAL_IP,
        user_agent="TestBrowser/1.0",
    )

    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert (
        str(req.url)
        == "https://recaptchaenterprise.googleapis.com/v1/projects/my-proj/assessments"
    )
    assert "key=" not in str(req.url)
    assert req.headers["x-goog-api-key"] == "gcp-api-secret-key"
    assert json.loads(req.content) == {
        "event": {
            "token": "recap-token",
            "siteKey": "recaptcha-site-key",
            "expectedAction": "signup",
            "userIpAddress": _GLOBAL_IP,
            "userAgent": "TestBrowser/1.0",
        }
    }


@pytest.mark.parametrize(
    ("token_props", "expected_fragment"),
    [
        (
            {
                "valid": False,
                "invalidReason": "EXPIRED",
                "action": RECAPTCHA_SIGNUP_ACTION,
            },
            "invalidReason=EXPIRED",
        ),
        ({"valid": True, "action": "login"}, "action=login"),
        ({}, "valid=None"),
    ],
)
async def test_recaptcha_enterprise_rejects_invalid_token_or_action_mismatch(
    token_props: dict[str, Any],
    expected_fragment: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tokenProperties": token_props})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError),
    ):
        await verifier.verify(_recaptcha_config(), "recap-token")

    assert expected_fragment in caplog.text
    assert "recap-token" not in caplog.text
    assert "gcp-api-secret-key" not in caplog.text


async def test_recaptcha_enterprise_score_mode_enforces_min_score(
    caplog: pytest.LogCaptureFixture,
) -> None:
    response_payload: dict[str, Any] = {
        "tokenProperties": {"valid": True, "action": RECAPTCHA_SIGNUP_ACTION},
        "riskAnalysis": {"score": 0.5},
    }

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response_payload)

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    config = _recaptcha_config(recaptcha_mode=RecaptchaMode.score, min_score=0.5)

    await verifier.verify(config, "recap-token")

    response_payload["riskAnalysis"] = {"score": 0.49}
    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError),
    ):
        await verifier.verify(config, "recap-token")
    assert "score=0.49" in caplog.text
    assert "min_score=0.5" in caplog.text
    assert "recap-token" not in caplog.text
    assert "gcp-api-secret-key" not in caplog.text

    caplog.clear()
    response_payload["riskAnalysis"] = {}
    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError),
    ):
        await verifier.verify(config, "recap-token")
    assert "score=None" in caplog.text
    assert "recap-token" not in caplog.text
    assert "gcp-api-secret-key" not in caplog.text


@pytest.mark.parametrize(
    "raw_score",
    [b"NaN", b"Infinity", b"-Infinity", b"true"],
)
async def test_recaptcha_enterprise_score_mode_rejects_non_finite_and_bool_scores(
    raw_score: bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        body = (
            b'{"tokenProperties":{"valid":true,"action":"signup"},'
            b'"riskAnalysis":{"score":' + raw_score + b"}}"
        )
        return httpx.Response(
            200,
            content=body,
            headers={"content-type": "application/json"},
        )

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    config = _recaptcha_config(recaptcha_mode=RecaptchaMode.score, min_score=0.5)

    with (
        caplog.at_level(logging.WARNING, logger="infrastructure.captcha"),
        pytest.raises(CaptchaFailedError),
    ):
        await verifier.verify(config, "recap-non-finite-token")

    assert "recaptcha_enterprise score rejected" in caplog.text
    assert "recap-non-finite-token" not in caplog.text
    assert "gcp-api-secret-key" not in caplog.text


def test_public_ip_rejects_ipv4_mapped_loopback() -> None:
    assert _public_ip("::ffff:127.0.0.1") is None


async def test_non_object_json_raises_unavailable() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    with pytest.raises(CaptchaUnavailableError):
        await verifier.verify(_turnstile_config(), "tok")


def test_captcha_config_hides_secret_from_repr_and_str() -> None:
    secret = "ultra-secret-captcha-key-999"
    config = _turnstile_config(secret_key=secret)
    assert secret not in repr(config)
    assert secret not in str(config)


@pytest.mark.parametrize("failure_mode", ["http_500", "timeout", "bad_json"])
async def test_upstream_http_error_timeout_and_bad_json_raise_unavailable_without_leaking_secret(
    failure_mode: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "super-secret-value-xyz"

    def handler(request: httpx.Request) -> httpx.Response:
        if failure_mode == "http_500":
            return httpx.Response(500, text=f"error with {secret}")
        if failure_mode == "timeout":
            raise httpx.ConnectTimeout(f"timed out {secret}", request=request)
        return httpx.Response(200, content=b"not-valid-json{")

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    config = _turnstile_config(secret_key=secret)

    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(CaptchaUnavailableError) as exc_info,
    ):
        await verifier.verify(config, "tok-abc")

    exc = exc_info.value
    assert exc.code == "CAPTCHA_UNAVAILABLE"
    assert exc.http_status == 502
    assert secret not in exc.public_message()
    assert "tok-abc" not in exc.public_message()

    exc.log()
    assert secret not in caplog.text
    assert "tok-abc" not in caplog.text


async def test_empty_token_and_none_provider() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"success": True})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))

    await verifier.verify(
        CaptchaConfig(
            provider=CaptchaProvider.none,
            site_key="",
            secret_key="",
        ),
        "",
    )
    assert called is False

    with pytest.raises(CaptchaFailedError):
        await verifier.verify(_turnstile_config(), "   ")
    assert called is False


def test_public_config_serializes_camel_case_and_singleton_wired() -> None:
    model = CaptchaPublicConfig(
        provider="recaptcha_enterprise",
        site_key="site-123",
        recaptcha_mode=RecaptchaMode.score,
    )
    assert model.model_dump(by_alias=True) == {
        "provider": "recaptcha_enterprise",
        "siteKey": "site-123",
        "recaptchaMode": RecaptchaMode.score,
    }
    assert CaptchaVerifierDep is not None
    assert get_captcha_verifier() is get_captcha_verifier()


async def test_recaptcha_enterprise_url_encodes_project_id_and_requires_it() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "tokenProperties": {"valid": True, "action": RECAPTCHA_SIGNUP_ACTION}
            },
        )

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    await verifier.verify(_recaptcha_config(project_id="org/proj 1"), "tok")
    assert (
        str(captured[0].url)
        == "https://recaptchaenterprise.googleapis.com/v1/projects/org%2Fproj%201/assessments"
    )

    with pytest.raises(CaptchaUnavailableError):
        await verifier.verify(_recaptcha_config(project_id=None), "tok")


async def test_string_provider_and_mode_are_coerced() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if "recaptchaenterprise.googleapis.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "tokenProperties": {
                        "valid": True,
                        "action": RECAPTCHA_SIGNUP_ACTION,
                    },
                    "riskAnalysis": {"score": 0.4},
                },
            )
        return httpx.Response(200, json={"success": True})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    uncoerced_turnstile: Any = "turnstile"
    await verifier.verify(_turnstile_config(provider=uncoerced_turnstile), "tok")
    assert len(captured) == 1
    assert (
        str(captured[0].url)
        == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    )

    uncoerced_recap: Any = "recaptcha_enterprise"
    uncoerced_score: Any = "score"
    with pytest.raises(CaptchaFailedError):
        await verifier.verify(
            _recaptcha_config(provider=uncoerced_recap, recaptcha_mode=uncoerced_score),
            "tok",
        )


async def test_unsupported_provider_fails_closed() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"success": True})

    verifier = CaptchaVerifier(transport=httpx.MockTransport(handler))
    unknown_provider: Any = "unknown"
    with pytest.raises(CaptchaUnavailableError):
        await verifier.verify(_turnstile_config(provider=unknown_provider), "tok")
    assert called is False
