"""SAML 2.0 single sign-on use cases: send the AuthnRequest, and consume the Response.

:meth:`SamlLoginService.start` builds the HTTP-Redirect URL carrying an
AuthnRequest plus an encrypted, short-lived state cookie carrying the tenant id,
the request ``ID``, the ACS URL and the page to return to (no database row).
:meth:`SamlLoginService.complete` takes the ``SAMLResponse`` the IdP POSTs to
the ACS, checks it against that cookie with :func:`infrastructure.saml.validate_response`
-- the bearer confirmation must answer this browser's own request -- marks that
request answered, so the same response cannot be posted again for a second
session, and hands the claims to :class:`services.sso.SsoAccountResolver`.

Only SP-initiated sign-in exists: an IdP-initiated response has no state
cookie, so it is refused as ``failed``.
"""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from config import get_settings
from infrastructure.saml import (
    SamlError,
    SamlIdp,
    authn_request_url,
    parse_idp_metadata,
    validate_response,
)
from infrastructure.secret_cipher import SecretCipher
from models.tenant import SsoProtocol, Tenant, saml_acs_url, saml_sp_entity_id
from repositories.saml_used_request import SamlUsedRequestRepository
from repositories.tenant import TenantRepository
from repositories.user import UserRepository
from repositories.user_group import UserGroupRepository
from services.auth import AuthService
from services.sso import (
    STATE_TTL_SECONDS,
    SsoAccountResolver,
    SsoErrorCode,
    SsoLoginResult,
    SsoStart,
    load_tenant,
    next_path_from_state,
    read_state,
    refuse,
    safe_next_path,
    sign_in_origin,
    sso_configured,
)

#: Name of the cookie carrying the encrypted sign-in state to the ACS.
STATE_COOKIE_NAME = "a2flow_saml_state"


class SamlLoginService:
    """Runs a tenant's SAML 2.0 sign-in from redirect to session."""

    def __init__(
        self,
        *,
        tenants: TenantRepository,
        users: UserRepository,
        auth: AuthService,
        cipher: SecretCipher,
        groups_for_tenant: Callable[[str], UserGroupRepository],
        used_requests: SamlUsedRequestRepository,
    ) -> None:
        """Initialize the service.

        Args:
            tenants: Resolves the tenant by id.
            users: Finds, links and creates users.
            auth: Mints the session.
            cipher: The master cipher, which encrypts the state cookie.
            groups_for_tenant: Builds an unrestricted user-group repository
                scoped to the given tenant id.
            used_requests: Records which AuthnRequests a response answered.
        """
        self._tenants = tenants
        self._cipher = cipher
        self._used_requests = used_requests
        self._accounts = SsoAccountResolver(
            users=users, auth=auth, groups_for_tenant=groups_for_tenant
        )

    def _idp(self, tenant: Tenant) -> SamlIdp:
        """Return the tenant's identity provider.

        Raises:
            SsoLoginError: ``unavailable`` if SAML SSO is off or incomplete, or
                the stored metadata no longer parses.
        """
        if not (
            tenant.sso_protocol == SsoProtocol.saml
            and sso_configured(tenant)
            and tenant.saml_idp_metadata
        ):
            raise refuse(SsoErrorCode.unavailable, tenant.id, "SSO off or incomplete")
        try:
            return parse_idp_metadata(tenant.saml_idp_metadata)
        except SamlError as exc:
            raise refuse(SsoErrorCode.unavailable, tenant.id, str(exc)) from exc

    async def start(
        self, tenant: Tenant, *, on_subdomain: bool = False, next_path: str = "/"
    ) -> SsoStart:
        """Begin a sign-in for ``tenant``, which :class:`services.sso_login.SsoLoginService` found enabled.

        The IdP is told to POST back to the ACS on the address the sign-in
        started at -- ``APP_BASE_URL`` or the tenant's own subdomain of it --
        so the session cookie lands where the user is.

        Args:
            tenant: The tenant signing in.
            on_subdomain: Whether the sign-in started on the tenant's subdomain.
            next_path: The page to return to once signed in; anything that is
                not a path on this site becomes ``/``.

        Raises:
            SsoLoginError: ``unavailable`` for SSO off or incomplete, unusable
                metadata, or ``app_base_url`` unset.
        """
        idp = self._idp(tenant)
        entity_id = saml_sp_entity_id(get_settings().app_base_url, tenant.name)
        acs_url = saml_acs_url(sign_in_origin(tenant.name, on_subdomain))
        if entity_id is None or acs_url is None:
            raise refuse(SsoErrorCode.unavailable, tenant.id, "no sign-in origin")
        url, request_id = authn_request_url(
            idp, sp_entity_id=entity_id, acs_url=acs_url
        )
        cookie = self._cipher.encrypt(
            json.dumps(
                {
                    "t": tenant.id,
                    "i": request_id,
                    "a": acs_url,
                    "x": safe_next_path(next_path),
                }
            )
        )
        return SsoStart(
            authorization_url=url, state_cookie=cookie, protocol=SsoProtocol.saml
        )

    def next_path_of(self, state_cookie: str | None) -> str:
        """Return the page a sign-in was to return to (see :func:`services.sso.next_path_from_state`).

        Args:
            state_cookie: The cookie :meth:`start` set, if the browser sent it.
        """
        return next_path_from_state(self._cipher, state_cookie)

    async def complete(
        self, *, state_cookie: str | None, saml_response: str | None
    ) -> SsoLoginResult:
        """Finish a sign-in from the ``SAMLResponse`` the IdP POSTed to the ACS.

        Args:
            state_cookie: The cookie :meth:`start` set.
            saml_response: The ``SAMLResponse`` form field.

        Returns:
            The session, minted as password login does, and the page
            :meth:`start` was asked to return to.

        Raises:
            SsoLoginError: With the public reason; see :mod:`services.sso`.
                A second response to the same request is ``failed``.
        """
        if not state_cookie or not saml_response:
            raise refuse(SsoErrorCode.failed, None, "missing ACS input")
        payload = read_state(self._cipher, state_cookie, ("t", "i", "a"))
        tenant = await load_tenant(self._tenants, payload["t"])
        idp = self._idp(tenant)
        entity_id = saml_sp_entity_id(get_settings().app_base_url, tenant.name)
        if entity_id is None:
            raise refuse(SsoErrorCode.unavailable, tenant.id, "no sign-in origin")
        try:
            # Signature checks are CPU work on an unauthenticated endpoint: off the loop.
            claims = await asyncio.to_thread(
                validate_response,
                saml_response,
                idp=idp,
                sp_entity_id=entity_id,
                acs_url=payload["a"],
                request_id=payload["i"],
                groups_attribute=tenant.sso_groups_claim,
            )
        except SamlError as exc:
            raise refuse(SsoErrorCode.failed, tenant.id, str(exc)) from exc
        # The state cookie dies by then, so the request can never be answered again.
        now = datetime.now(UTC)
        if not await self._used_requests.consume(
            payload["i"],
            expires_at=now + timedelta(seconds=STATE_TTL_SECONDS),
            now=now,
        ):
            raise refuse(SsoErrorCode.failed, tenant.id, "response replayed")
        result = await self._accounts.resolve(tenant, claims)
        return SsoLoginResult(
            user=result.user,
            session_token=result.session_token,
            csrf_token=result.csrf_token,
            next_path=safe_next_path(payload.get("x")),
        )
