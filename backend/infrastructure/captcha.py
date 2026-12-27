"""CAPTCHA verification adapter for self-service sign-up.

Supports Cloudflare Turnstile, hCaptcha, and Google Cloud reCAPTCHA
Enterprise over ``httpx.AsyncClient`` without adding third-party provider SDKs.

Verification is strictly fail-closed:
- Rejected or invalid tokens raise :class:`repositories.exceptions.CaptchaFailedError`.
- Network errors, timeouts, non-2xx responses, and malformed JSON raise
  :class:`repositories.exceptions.CaptchaUnavailableError`.

Tokens and secret keys are never logged, and Google Cloud API keys are sent
exclusively via the ``x-goog-api-key`` request header.
"""

import ipaddress
import logging
import math
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from repositories.exceptions import CaptchaFailedError, CaptchaUnavailableError

#: Action name expected on reCAPTCHA Enterprise sign-up assessments.
RECAPTCHA_SIGNUP_ACTION = "signup"

logger = logging.getLogger(__name__)

_TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_HCAPTCHA_VERIFY_URL = "https://api.hcaptcha.com/siteverify"
_RECAPTCHA_ASSESSMENT_URL = (
    "https://recaptchaenterprise.googleapis.com/v1/projects/{project_id}/assessments"
)
_HTTP_TIMEOUT_SECONDS = 10.0


class CaptchaProvider(StrEnum):
    """Supported CAPTCHA providers for self-service sign-up."""

    none = "none"
    turnstile = "turnstile"
    hcaptcha = "hcaptcha"
    recaptcha_enterprise = "recaptcha_enterprise"


class RecaptchaMode(StrEnum):
    """Assessment evaluation mode for Google Cloud reCAPTCHA Enterprise."""

    checkbox = "checkbox"
    score = "score"


class CaptchaPublicConfig(BaseModel):
    """Public CAPTCHA widget configuration exposed to unauthenticated clients.

    Attributes:
        provider: Active CAPTCHA provider identifier.
        site_key: Public site key rendered by the client widget.
        recaptcha_mode: Evaluation mode when ``provider`` is
            ``recaptcha_enterprise``; ``None`` otherwise.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Literal["turnstile", "hcaptcha", "recaptcha_enterprise"]
    site_key: str
    recaptcha_mode: RecaptchaMode | None = None


@dataclass(frozen=True)
class CaptchaConfig:
    """Resolved server-side CAPTCHA configuration used to verify a token.

    Attributes:
        provider: Active CAPTCHA provider.
        site_key: Public site key.
        secret_key: Provider secret or Google Cloud API key.
        project_id: Google Cloud project ID for reCAPTCHA Enterprise.
        recaptcha_mode: Evaluation mode for reCAPTCHA Enterprise.
        min_score: Minimum acceptable risk score when ``recaptcha_mode`` is
            :attr:`RecaptchaMode.score`.
    """

    provider: CaptchaProvider
    site_key: str
    secret_key: str = field(repr=False)
    project_id: str | None = None
    recaptcha_mode: RecaptchaMode = RecaptchaMode.checkbox
    min_score: float = 0.5


def _public_ip(remote_ip: str | None) -> str | None:
    """Return ``remote_ip`` normalized if it is a globally routable IP address.

    Non-global (loopback, private, link-local, documentation, reserved,
    multicast, or IPv4-mapped non-global) and unparseable values return
    ``None`` so internal proxy addresses are never forwarded upstream.

    Args:
        remote_ip: Raw client IP string, or ``None``.

    Returns:
        Normalized IP string if globally routable, otherwise ``None``.
    """
    if not remote_ip:
        return None
    try:
        addr = ipaddress.ip_address(remote_ip.strip())
    except ValueError:
        return None

    candidates: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [addr]
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        candidates.append(addr.ipv4_mapped)
    if any(
        not candidate.is_global or candidate.is_multicast for candidate in candidates
    ):
        return None
    return str(addr)


class CaptchaVerifier:
    """Async verifier for Turnstile, hCaptcha, and reCAPTCHA Enterprise tokens."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        """Initialize the verifier with an internal ``httpx.AsyncClient``.

        Args:
            transport: Optional custom transport for unit tests.
        """
        self._client = httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT_SECONDS,
            transport=transport,
            follow_redirects=False,
        )

    async def verify(
        self,
        config: CaptchaConfig,
        token: str,
        *,
        remote_ip: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Verify a CAPTCHA response token against the configured provider.

        Args:
            config: Resolved CAPTCHA configuration.
            token: User-submitted CAPTCHA token.
            remote_ip: Optional client IP; forwarded only if globally routable.
            user_agent: Optional client User-Agent header (used by reCAPTCHA
                Enterprise).

        Raises:
            CaptchaFailedError: If the token is blank or rejected by the
                provider (including action mismatch or low risk score).
            CaptchaUnavailableError: If the provider cannot be reached, returns
                a non-2xx status, or returns invalid JSON.
        """
        try:
            provider = CaptchaProvider(config.provider)
        except ValueError as exc:
            raise CaptchaUnavailableError(
                f"unsupported CAPTCHA provider: {config.provider!r}"
            ) from exc

        if provider == CaptchaProvider.none:
            return
        if not token or not token.strip():
            raise CaptchaFailedError()

        client_ip = _public_ip(remote_ip)
        if provider == CaptchaProvider.turnstile:
            await self._verify_turnstile(config, token, client_ip)
        elif provider == CaptchaProvider.hcaptcha:
            await self._verify_hcaptcha(config, token, client_ip)
        elif provider == CaptchaProvider.recaptcha_enterprise:
            await self._verify_recaptcha_enterprise(
                config, token, client_ip, user_agent
            )
        else:
            raise CaptchaUnavailableError(
                f"unhandled CAPTCHA provider: {provider.value}"
            )

    async def _post_and_parse_json(
        self,
        provider: CaptchaProvider,
        url: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """POST to an upstream verification endpoint and return its JSON object.

        Never embeds request bodies, tokens, headers, or secrets in raised
        error details.
        """
        try:
            response = await self._client.post(url, **kwargs)
        except httpx.HTTPError as exc:
            raise CaptchaUnavailableError(
                f"{provider.value} request failed: {type(exc).__name__}"
            ) from exc

        if not response.is_success:
            raise CaptchaUnavailableError(
                f"{provider.value} returned HTTP {response.status_code}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise CaptchaUnavailableError(
                f"{provider.value} returned invalid JSON"
            ) from exc

        if not isinstance(payload, dict):
            raise CaptchaUnavailableError(f"{provider.value} returned non-object JSON")
        return payload

    async def _verify_turnstile(
        self,
        config: CaptchaConfig,
        token: str,
        client_ip: str | None,
    ) -> None:
        """Verify a Cloudflare Turnstile token."""
        body: dict[str, str] = {
            "secret": config.secret_key,
            "response": token,
        }
        if client_ip is not None:
            body["remoteip"] = client_ip

        payload = await self._post_and_parse_json(
            CaptchaProvider.turnstile,
            _TURNSTILE_VERIFY_URL,
            json=body,
        )
        if payload.get("success") is not True:
            logger.warning(
                "%s CAPTCHA verification rejected (error-codes=%s)",
                CaptchaProvider.turnstile.value,
                payload.get("error-codes"),
            )
            raise CaptchaFailedError()

    async def _verify_hcaptcha(
        self,
        config: CaptchaConfig,
        token: str,
        client_ip: str | None,
    ) -> None:
        """Verify an hCaptcha token using form-encoded POST parameters."""
        form: dict[str, str] = {
            "secret": config.secret_key,
            "response": token,
            "sitekey": config.site_key,
        }
        if client_ip is not None:
            form["remoteip"] = client_ip

        payload = await self._post_and_parse_json(
            CaptchaProvider.hcaptcha,
            _HCAPTCHA_VERIFY_URL,
            data=form,
        )
        if payload.get("success") is not True:
            logger.warning(
                "%s CAPTCHA verification rejected (error-codes=%s)",
                CaptchaProvider.hcaptcha.value,
                payload.get("error-codes"),
            )
            raise CaptchaFailedError()

    async def _verify_recaptcha_enterprise(
        self,
        config: CaptchaConfig,
        token: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> None:
        """Verify a Google Cloud reCAPTCHA Enterprise assessment token."""
        if not config.project_id:
            raise CaptchaUnavailableError(
                "recaptcha_enterprise project_id is not configured"
            )

        url = _RECAPTCHA_ASSESSMENT_URL.format(
            project_id=quote(config.project_id, safe="")
        )
        event: dict[str, str] = {
            "token": token,
            "siteKey": config.site_key,
            "expectedAction": RECAPTCHA_SIGNUP_ACTION,
        }
        if client_ip is not None:
            event["userIpAddress"] = client_ip
        if user_agent:
            event["userAgent"] = user_agent

        payload = await self._post_and_parse_json(
            CaptchaProvider.recaptcha_enterprise,
            url,
            json={"event": event},
            headers={"x-goog-api-key": config.secret_key},
        )

        token_props = payload.get("tokenProperties")
        if (
            not isinstance(token_props, dict)
            or token_props.get("valid") is not True
            or token_props.get("action") != RECAPTCHA_SIGNUP_ACTION
        ):
            if isinstance(token_props, dict):
                valid = token_props.get("valid")
                invalid_reason = token_props.get("invalidReason")
                action = token_props.get("action")
            else:
                valid = None
                invalid_reason = None
                action = None
            logger.warning(
                "recaptcha_enterprise verification rejected "
                "(valid=%s, invalidReason=%s, action=%s)",
                valid,
                invalid_reason,
                action,
            )
            raise CaptchaFailedError()

        try:
            mode = RecaptchaMode(config.recaptcha_mode)
        except ValueError as exc:
            raise CaptchaUnavailableError(
                f"unsupported reCAPTCHA mode: {config.recaptcha_mode!r}"
            ) from exc

        if mode == RecaptchaMode.score:
            risk = payload.get("riskAnalysis")
            score = risk.get("score") if isinstance(risk, dict) else None
            if (
                not isinstance(score, int | float)
                or isinstance(score, bool)
                or not math.isfinite(float(score))
                or float(score) < config.min_score
            ):
                logger.warning(
                    "recaptcha_enterprise score rejected (score=%s, min_score=%s)",
                    score,
                    config.min_score,
                )
                raise CaptchaFailedError()
        elif mode != RecaptchaMode.checkbox:
            raise CaptchaUnavailableError(f"unhandled reCAPTCHA mode: {mode.value}")


@lru_cache(maxsize=1)
def get_captcha_verifier() -> CaptchaVerifier:
    """Return the process-wide :class:`CaptchaVerifier` singleton."""
    return CaptchaVerifier()
