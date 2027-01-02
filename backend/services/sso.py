"""Single sign-on shared by both protocols: refusals, return paths and accounts.

:mod:`services.oidc_login` and :mod:`services.saml_login` each verify an identity
their own way and hand it here as an OIDC-shaped claim set.
:class:`SsoAccountResolver` then resolves the user (by subject, else a trusted
e-mail link, else creation), syncs IdP-mapped group membership and mints the
session exactly as password login does.

Every refusal is a :class:`SsoLoginError` with one of four public codes; the
reason goes to the server log at ``warning`` only. Every refusal is decided
before the first write, so none leaves a half-provisioned user behind. That
includes an e-mail that is not a usable address (the admin UI could never save
such a user) and a new account whose e-mail an existing account already has.
"""

import json
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import Any
from urllib.parse import unquote

from pydantic import EmailStr, TypeAdapter, ValidationError

from config import get_settings
from infrastructure.saml import SamlError, parse_idp_metadata
from infrastructure.secret_cipher import SecretCipher
from models.tenant import SsoProtocol, Tenant
from models.user import User
from repositories.exceptions import UniqueViolationError
from repositories.tenant import TenantRepository
from repositories.user import UserRepository
from repositories.user_group import UserGroupRepository
from services.auth import AuthService, LoginResult

logger = logging.getLogger(__name__)

#: How long a started sign-in stays valid, in seconds (cookie and Fernet ``ttl``).
STATE_TTL_SECONDS = 600

_USERNAME_DROP = re.compile(r"[^a-zA-Z0-9._-]")
_USERNAME_MAX = 64
_NAME_MAX = 100
_EMAIL: TypeAdapter[str] = TypeAdapter(EmailStr)


class SsoErrorCode(StrEnum):
    """Public reason a sign-in was refused, shown to the user as a toast."""

    unavailable = "unavailable"
    failed = "failed"
    account_disabled = "account_disabled"
    not_permitted = "not_permitted"


class SsoLoginError(Exception):
    """A sign-in was refused.

    Attributes:
        code: The public reason; the message is for the server log only.
    """

    def __init__(self, code: SsoErrorCode, message: str) -> None:
        """Create the error.

        Args:
            code: The public reason.
            message: Log-only detail.
        """
        super().__init__(message)
        self.code = code


def safe_next_path(value: str | None) -> str:
    """Return ``value`` if it is a path on this site, else ``/``.

    Where a sign-in returns to comes from the browser, so only a path that
    stays on the current origin passes: it must start with one ``/`` and hold
    no backslash or control character, which rules out ``//evil.example`` and
    ``/\evil.example`` (both read by browsers as another host). It must also be
    a page of the app, not one the backend serves (``/api/*``,
    ``/openapi.json``): returning there lets a crafted link open a backend
    endpoint such as SSO start from the app's own script, which that endpoint
    takes as a same-site request. Dot segments are refused too, as is any
    percent-encoding of them, since browsers resolve ``/./api/…`` and
    ``/%2e/api/…`` to ``/api/…`` before sending, and a trailing space, which
    they drop (``/openapi.json ``). The frontend's ``safeNextPath`` applies the
    same rule.

    Args:
        value: The path the sign-in was asked to return to.
    """
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or value.endswith(" ")
        or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value)
    ):
        return "/"
    # Decoded and lowercased to err on the safe side: no app page looks like these.
    path = unquote(re.split(r"[?#]", value, maxsplit=1)[0]).lower()
    segments = path.split("/")
    if (
        any(s in (".", "..") for s in segments)
        or segments[1] == "api"
        or path == "/openapi.json"
    ):
        return "/"
    return value


@dataclass
class SsoLoginResult(LoginResult):
    """A finished SSO sign-in: the session, plus where the browser goes next.

    Attributes:
        next_path: The page the sign-in started from (see :func:`safe_next_path`).
    """

    next_path: str = "/"


@dataclass(frozen=True)
class SsoStart:
    """Where to send the browser, and the state cookie to set on the way.

    Attributes:
        authorization_url: The identity provider's sign-in URL (the OIDC
            authorization URL, or the SAML redirect carrying an AuthnRequest).
        state_cookie: Encrypted sign-in state for the protocol's state cookie.
        protocol: The protocol, which decides that cookie's name and scope.
    """

    authorization_url: str
    state_cookie: str
    protocol: SsoProtocol


def normalize_username(candidates: Sequence[str | None]) -> str:
    """Return a username built from the first usable candidate.

    Each candidate is stripped of characters outside ``[a-zA-Z0-9._-]`` and
    truncated to 64 characters; the first with at least 3 characters left wins.

    Args:
        candidates: Raw values in order of preference (``None`` is skipped).

    Returns:
        The normalised username, or ``"user"`` when no candidate qualifies.
    """
    for candidate in candidates:
        name = _USERNAME_DROP.sub("", candidate or "")[:_USERNAME_MAX]
        if len(name) >= 3:
            return name
    return "user"


def claim_text(value: Any) -> str:
    """Return ``value`` stripped when it is a string, else ``""``."""
    return value.strip() if isinstance(value, str) else ""


def _groups(value: Any) -> list[str]:
    """Read a groups claim: a string is one group, a non-list is none."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [g for g in value if isinstance(g, str)]
    return []


def is_overage(claims: dict[str, Any], groups_claim: str) -> bool:
    """Return whether the IdP moved the groups claim out of the token (Entra)."""
    names = claims.get("_claim_names")
    return isinstance(names, dict) and groups_claim in names


def next_path_from_state(cipher: SecretCipher, state_cookie: str | None) -> str:
    """Return the page a sign-in was to return to, read from its state cookie.

    For a callback that failed: the login page it lands on keeps that page,
    so signing in again still ends there. The cookie's age is not checked --
    it only picks a path on this site -- and anything unreadable gives ``/``.

    Args:
        cipher: The master cipher the state cookie was encrypted with.
        state_cookie: The cookie the sign-in's start set, if the browser sent it.
    """
    if not state_cookie:
        return "/"
    try:
        payload = json.loads(cipher.decrypt(state_cookie))
    except ValueError:
        return "/"
    return safe_next_path(payload.get("x") if isinstance(payload, dict) else None)


def read_state(
    cipher: SecretCipher, state_cookie: str, keys: tuple[str, ...]
) -> dict[str, Any]:
    """Decrypt a sign-in's state cookie and check it carries ``keys`` as strings.

    Args:
        cipher: The master cipher the state cookie was encrypted with.
        state_cookie: The cookie the sign-in's start set.
        keys: The payload keys the protocol's callback needs.

    Raises:
        SsoLoginError: ``failed`` for a cookie that is tampered with, older than
            :data:`STATE_TTL_SECONDS`, or missing one of ``keys``.
    """
    try:
        payload = json.loads(cipher.decrypt(state_cookie, ttl=STATE_TTL_SECONDS))
    except ValueError as exc:
        raise refuse(SsoErrorCode.failed, None, "bad or expired state") from exc
    if not isinstance(payload, dict) or not all(
        isinstance(payload.get(k), str) for k in keys
    ):
        raise refuse(SsoErrorCode.failed, None, "malformed state")
    return payload


async def load_tenant(tenants: TenantRepository, tenant_id: str) -> Tenant:
    """Return the tenant a state cookie names, if it can still sign in.

    Raises:
        SsoLoginError: ``failed`` if the tenant is gone, ``account_disabled``
            if it is disabled.
    """
    tenant = await tenants.get(tenant_id)
    if tenant is None:
        raise refuse(SsoErrorCode.failed, tenant_id, "tenant gone")
    if not tenant.enabled:
        raise refuse(SsoErrorCode.account_disabled, tenant.id, "tenant disabled")
    return tenant


def sign_in_origin(tenant_name: str, on_subdomain: bool) -> str | None:
    """Return the origin a sign-in happens at: ``APP_BASE_URL`` or the tenant's subdomain of it.

    Args:
        tenant_name: The tenant signing in.
        on_subdomain: Whether the sign-in started on the tenant's subdomain.
    """
    settings = get_settings()
    return (
        settings.tenant_origin(tenant_name) if on_subdomain else settings.app_base_url
    )


def sso_settings_complete(get: Callable[[str], Any]) -> bool:
    """Return whether the SSO fields read through ``get`` are all set for their protocol.

    The one rule for both a saved tenant (:func:`sso_configured`) and a write
    about to be saved (:class:`services.tenant.TenantService`). The SAML
    metadata is only checked for presence; it is validated when saved.

    Args:
        get: Returns a tenant field's value by name.
    """
    if get("sso_protocol") == SsoProtocol.saml:
        return bool(get("saml_idp_metadata"))
    return bool(
        get("oidc_issuer")
        and get("oidc_client_id")
        and (get("oidc_client_secret") or get("oidc_client_secret_ref"))
    )


def sso_configured(tenant: Tenant) -> bool:
    """Return whether ``tenant`` has SSO on with its protocol's fields all set.

    A sign-in that cannot use what is stored is refused as ``unavailable``.
    """
    return tenant.sso_enabled and sso_settings_complete(partial(getattr, tenant))


def sso_provider(get: Callable[[str], Any]) -> tuple[str | None, ...]:
    """Return what identifies the identity provider the fields read through ``get`` name.

    A subject is only unique per provider, so linked subjects are reset when
    this changes: the OIDC issuer and client id, or the SAML IdP's entity id
    (a new certificate for the same IdP keeps it). Fields of the protocol not
    in use do not count.

    Args:
        get: Returns a tenant field's value by name.
    """
    if get("sso_protocol") != SsoProtocol.saml:
        return (SsoProtocol.oidc, get("oidc_issuer"), get("oidc_client_id"))
    metadata = get("saml_idp_metadata")
    try:
        entity_id = parse_idp_metadata(metadata).entity_id if metadata else None
    except SamlError:
        entity_id = None
    return (SsoProtocol.saml, entity_id)


class SsoAccountResolver:
    """Turns a verified identity into a session for one of the tenant's users."""

    def __init__(
        self,
        *,
        users: UserRepository,
        auth: AuthService,
        groups_for_tenant: Callable[[str], UserGroupRepository],
    ) -> None:
        """Initialize the resolver.

        Args:
            users: Finds, links and creates users.
            auth: Mints the session.
            groups_for_tenant: Builds an unrestricted user-group repository
                scoped to the given tenant id.
        """
        self._users = users
        self._auth = auth
        self._groups_for_tenant = groups_for_tenant

    async def resolve(self, tenant: Tenant, claims: dict[str, Any]) -> LoginResult:
        """Resolve, link or create the user, sync groups and mint the session.

        Args:
            tenant: The tenant signing in.
            claims: The verified identity: ``sub`` plus the optional
                ``email``, ``email_verified``, ``preferred_username``,
                ``given_name``, ``family_name``, ``name``, the groups under
                ``tenant.sso_groups_claim`` and an overage marker in
                ``_claim_names``.

        Raises:
            SsoLoginError: With the public reason; see the module docstring.
        """
        sub: str = claims["sub"]
        groups_repo = self._groups_for_tenant(tenant.id)
        overage = is_overage(claims, tenant.sso_groups_claim)
        idp_groups = _groups(claims.get(tenant.sso_groups_claim))

        user = await self._users.get_by_sso_subject(tenant.id, sub)
        if user is not None:
            _require_active(user, tenant.id)
            return await self._finish(user, tenant.id, groups_repo, overage, idp_groups)

        email = claim_text(claims.get("email"))
        if not email:
            raise refuse(SsoErrorCode.failed, tenant.id, "no e-mail claim")
        try:
            _EMAIL.validate_python(email)
        except ValidationError as exc:
            raise refuse(
                SsoErrorCode.failed, tenant.id, "unusable e-mail claim"
            ) from exc
        key = email.casefold()
        matches = [
            u
            for u in await self._users.list_by_email(tenant.id, email)
            # A service account never signs in, so SSO must not link to it.
            if u.email.strip().casefold() == key and not u.service_account
        ]
        unlinked = [u for u in matches if u.sso_subject is None]
        trusted = claims.get("email_verified") is True or tenant.sso_trust_email

        if trusted and unlinked:
            if len(unlinked) > 1:
                raise refuse(SsoErrorCode.failed, tenant.id, "several e-mail matches")
            _require_active(unlinked[0], tenant.id)
            try:
                user = await self._users.set_sso_subject(unlinked[0].id, sub)
            except UniqueViolationError as exc:
                raise refuse(SsoErrorCode.failed, tenant.id, "link race") from exc
            return await self._finish(user, tenant.id, groups_repo, overage, idp_groups)

        if overage:
            raise refuse(SsoErrorCode.not_permitted, tenant.id, "groups overage")
        mapped = await groups_repo.list_mapped()
        if not any(g.idp_group in idp_groups for g in mapped):
            raise refuse(SsoErrorCode.not_permitted, tenant.id, "no mapped group")
        if matches:
            # Untrusted e-mail, or one already tied to another subject: never
            # mint a second account for an address the tenant already holds.
            raise refuse(
                SsoErrorCode.failed, tenant.id, "e-mail already used by an account"
            )

        username = await self._free_username(
            tenant.id,
            normalize_username(
                [claim_text(claims.get("preferred_username")), email.partition("@")[0]]
            ),
        )
        first, _, last = claim_text(claims.get("name")).partition(" ")
        try:
            user = await self._users.create_sso_user(
                tenant_id=tenant.id,
                username=username,
                first_name=(claim_text(claims.get("given_name")) or first or username)[
                    :_NAME_MAX
                ],
                last_name=(
                    claim_text(claims.get("family_name")) or last.strip() or username
                )[:_NAME_MAX],
                email=email,
                email_verified=trusted,
                sso_subject=sub,
            )
        except UniqueViolationError as exc:
            raise refuse(SsoErrorCode.failed, tenant.id, "creation race") from exc
        return await self._finish(user, tenant.id, groups_repo, False, idp_groups)

    async def _free_username(self, tenant_id: str, base: str) -> str:
        """Return ``base``, or ``base-2``, ``base-3`` ... whichever is free."""
        name, n = base, 1
        while await self._users.get_by_username(name, tenant_id=tenant_id):
            n += 1
            suffix = f"-{n}"
            name = base[: _USERNAME_MAX - len(suffix)] + suffix
        return name

    async def _finish(
        self,
        user: User,
        tenant_id: str,
        groups_repo: UserGroupRepository,
        overage: bool,
        idp_groups: list[str],
    ) -> LoginResult:
        """Sync mapped-group membership (unless overage) and mint the session."""
        if overage:
            logger.warning(
                "SSO groups overage for tenant %s; keeping memberships", tenant_id
            )
        else:
            await groups_repo.sync_mapped_membership(user.id, idp_groups)
        return await self._auth.start_session(user)


def _require_active(user: User, tenant_id: str) -> None:
    """Refuse a disabled or soft-deleted user with ``account_disabled``."""
    if not user.enabled or user.deleted_at is not None:
        raise refuse(SsoErrorCode.account_disabled, tenant_id, "user disabled")


def refuse(code: SsoErrorCode, tenant_id: str | None, reason: str) -> SsoLoginError:
    """Log a refusal at ``warning`` and return the error to raise.

    Args:
        code: The public reason.
        tenant_id: The tenant concerned, when known.
        reason: Log-only detail; never a token, code, secret or claim set.
    """
    logger.warning(
        "SSO sign-in refused (%s) for tenant %s: %s", code, tenant_id, reason
    )
    return SsoLoginError(code, reason)
