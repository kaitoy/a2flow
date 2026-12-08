"""OIDC single sign-on use cases: start the code flow, and complete it.

:meth:`OidcLoginService.start` builds the identity provider's authorization URL
plus an encrypted, short-lived state cookie carrying the tenant id, ``state``,
``nonce`` and PKCE verifier (no database row). :meth:`OidcLoginService.complete`
checks that cookie against the callback, exchanges the code, validates the ID
token, then hands the claims to :class:`services.sso.SsoAccountResolver`.

Refusals are :class:`services.sso.SsoLoginError`. ``start`` answers
``unavailable`` for every reason SSO cannot begin, so it never reveals whether a
tenant exists.
"""

import json
import secrets
from collections.abc import Callable
from typing import Any

from infrastructure.oidc_client import (
    OidcClient,
    OidcError,
    OidcProviderMetadata,
    make_pkce_pair,
)
from infrastructure.secret_cipher import SecretCipher, data_key_cipher
from infrastructure.secret_resolver import SecretResolver
from models.tenant import SsoProtocol, Tenant, oidc_redirect_uri
from repositories.exceptions import SecretResolutionError
from repositories.tenant import TenantRepository
from repositories.user import UserRepository
from repositories.user_group import UserGroupRepository
from services.auth import AuthService
from services.sso import (
    SsoAccountResolver,
    SsoErrorCode,
    SsoLoginResult,
    SsoStart,
    claim_text,
    is_overage,
    load_tenant,
    next_path_from_state,
    read_state,
    refuse,
    safe_next_path,
    sign_in_origin,
    sso_configured,
)

#: Name of the cookie carrying the encrypted sign-in state between the redirects.
STATE_COOKIE_NAME = "a2flow_oidc_state"

_SUBJECT_MAX = 255


class OidcLoginService:
    """Runs a tenant's OpenID Connect sign-in from redirect to session."""

    def __init__(
        self,
        *,
        tenants: TenantRepository,
        users: UserRepository,
        auth: AuthService,
        oidc: OidcClient,
        cipher: SecretCipher,
        groups_for_tenant: Callable[[str], UserGroupRepository],
        secrets_for_tenant: Callable[[str], SecretResolver],
    ) -> None:
        """Initialize the service.

        Args:
            tenants: Resolves the tenant by name or id.
            users: Finds, links and creates users.
            auth: Mints the session.
            oidc: Talks to the identity provider.
            cipher: The master cipher, which encrypts the state cookie. A
                tenant's stored client secret is decrypted with its data key.
            groups_for_tenant: Builds an unrestricted user-group repository
                scoped to the given tenant id.
            secrets_for_tenant: Builds the resolver of the given tenant's
                secrets, for a client secret the tenant references from one.
        """
        self._tenants = tenants
        self._oidc = oidc
        self._cipher = cipher
        self._secrets_for_tenant = secrets_for_tenant
        self._accounts = SsoAccountResolver(
            users=users, auth=auth, groups_for_tenant=groups_for_tenant
        )

    async def start(
        self, tenant: Tenant, *, on_subdomain: bool = False, next_path: str = "/"
    ) -> SsoStart:
        """Begin a sign-in for ``tenant``, which :class:`services.sso_login.SsoLoginService` found enabled.

        The identity provider is told to return to the address the sign-in
        started at -- the deployment's ``APP_BASE_URL``, or the tenant's own
        subdomain of it (:meth:`config.Settings.tenant_origin`) -- so the
        session cookie lands where the user is. That redirect URI rides in the
        state cookie for :meth:`complete` to repeat.

        Args:
            tenant: The tenant signing in.
            on_subdomain: Whether the sign-in started on the tenant's subdomain.
            next_path: The page to return to once signed in; anything that is
                not a path on this site becomes ``/``.

        Returns:
            The authorization URL and the encrypted state cookie.

        Raises:
            SsoLoginError: ``unavailable`` for SSO off or incompletely
                configured, ``app_base_url`` unset, or a discovery failure --
                indistinguishable on purpose.
        """
        meta = await self._provider(tenant)
        redirect_uri = oidc_redirect_uri(sign_in_origin(tenant.name, on_subdomain))
        if redirect_uri is None:
            raise refuse(SsoErrorCode.unavailable, tenant.id, "no sign-in origin")
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier, challenge = make_pkce_pair()
        cookie = self._cipher.encrypt(
            json.dumps(
                {
                    "t": tenant.id,
                    "s": state,
                    "n": nonce,
                    "v": verifier,
                    "r": redirect_uri,
                    "x": safe_next_path(next_path),
                }
            )
        )
        url = self._oidc.authorization_url(
            meta,
            client_id=tenant.oidc_client_id or "",
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            code_challenge=challenge,
        )
        return SsoStart(
            authorization_url=url, state_cookie=cookie, protocol=SsoProtocol.oidc
        )

    async def _provider(self, tenant: Tenant) -> OidcProviderMetadata:
        """Return the tenant's provider metadata.

        Raises:
            SsoLoginError: ``unavailable`` if OIDC SSO is off or incomplete,
                or discovery fails.
        """
        issuer = tenant.oidc_issuer
        if not (
            tenant.sso_protocol == SsoProtocol.oidc
            and sso_configured(tenant)
            and issuer
        ):
            raise refuse(SsoErrorCode.unavailable, tenant.id, "SSO off or incomplete")
        try:
            return await self._oidc.metadata(issuer)
        except OidcError as exc:
            raise refuse(SsoErrorCode.unavailable, tenant.id, str(exc)) from exc

    def next_path_of(self, state_cookie: str | None) -> str:
        """Return the page a sign-in was to return to, read from its state cookie.

        For a callback that failed: the login page it lands on keeps that page,
        so signing in again still ends there. The cookie's age is not checked --
        it only picks a path on this site -- and anything unreadable gives ``/``.

        Args:
            state_cookie: The cookie :meth:`start` set, if the browser sent it.
        """
        return next_path_from_state(self._cipher, state_cookie)

    async def complete(
        self,
        *,
        state_cookie: str | None,
        state: str | None,
        code: str | None,
        error: str | None,
    ) -> SsoLoginResult:
        """Finish a sign-in from the identity provider's callback.

        Args:
            state_cookie: The cookie :meth:`start` set.
            state: The callback's ``state`` parameter.
            code: The callback's ``code`` parameter.
            error: The callback's ``error`` parameter (the IdP refused).

        Returns:
            The session, minted as password login does, and the page
            :meth:`start` was asked to return to.

        Raises:
            SsoLoginError: With the public reason; see :mod:`services.sso`.
        """
        if error is not None:
            raise refuse(SsoErrorCode.failed, None, "identity provider error")
        if not state_cookie or not state or not code:
            raise refuse(SsoErrorCode.failed, None, "missing callback input")
        payload = read_state(self._cipher, state_cookie, ("t", "s", "n", "v", "r"))
        if not secrets.compare_digest(state.encode(), payload["s"].encode()):
            raise refuse(SsoErrorCode.failed, None, "state mismatch")
        tenant = await load_tenant(self._tenants, payload["t"])
        meta = await self._provider(tenant)
        claims = await self._claims(tenant, meta, payload["r"], code, payload)
        result = await self._accounts.resolve(tenant, claims)
        return SsoLoginResult(
            user=result.user,
            session_token=result.session_token,
            csrf_token=result.csrf_token,
            next_path=safe_next_path(payload.get("x")),
        )

    async def _claims(
        self,
        tenant: Tenant,
        meta: OidcProviderMetadata,
        redirect_uri: str,
        code: str,
        payload: dict[str, str],
    ) -> dict[str, Any]:
        """Exchange the code and return the validated claims.

        Userinfo is consulted only when the ID token lacks the e-mail or the
        groups claim (with no overage marker); its ``sub`` must equal the ID
        token's, and the ID token's claims win.
        """
        secret = await self._client_secret(tenant)
        client_id = tenant.oidc_client_id or ""
        try:
            tokens = await self._oidc.exchange_code(
                meta,
                client_id=client_id,
                client_secret=secret,
                code=code,
                redirect_uri=redirect_uri,
                code_verifier=payload["v"],
            )
            claims = await self._oidc.validate_id_token(
                meta, tokens["id_token"], client_id=client_id, nonce=payload["n"]
            )
        except OidcError as exc:
            raise refuse(SsoErrorCode.failed, tenant.id, str(exc)) from exc
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub or len(sub) > _SUBJECT_MAX:
            raise refuse(SsoErrorCode.failed, tenant.id, "unusable sub claim")

        groups_claim = tenant.sso_groups_claim
        needs_groups = groups_claim not in claims and not is_overage(
            claims, groups_claim
        )
        access_token = tokens.get("access_token")
        if (
            (not claim_text(claims.get("email")) or needs_groups)
            and meta.userinfo_endpoint
            and isinstance(access_token, str)
        ):
            try:
                info = await self._oidc.userinfo(meta, access_token)
            except OidcError as exc:
                raise refuse(SsoErrorCode.failed, tenant.id, str(exc)) from exc
            if info.get("sub") != sub:
                raise refuse(SsoErrorCode.failed, tenant.id, "userinfo sub mismatch")
            claims = {**info, **claims}
        return claims

    async def _client_secret(self, tenant: Tenant) -> str:
        """Return the tenant's client secret: referenced from a secret, or stored.

        A referenced secret is read at every sign-in, so rotating it (in Vault,
        say) takes effect without touching A2Flow.

        Raises:
            SsoLoginError: ``unavailable``, if the reference cannot be resolved
                or the stored secret no longer decrypts.
        """
        if tenant.oidc_client_secret_ref:
            try:
                return await self._secrets_for_tenant(tenant.id).resolve_ref(
                    tenant.oidc_client_secret_ref
                )
            except SecretResolutionError as exc:
                raise refuse(SsoErrorCode.unavailable, tenant.id, str(exc)) from exc
        try:
            cipher = data_key_cipher(tenant.data_key)
            return cipher.decrypt(tenant.oidc_client_secret or "")
        except ValueError as exc:
            raise refuse(
                SsoErrorCode.unavailable, tenant.id, "undecryptable client secret"
            ) from exc
