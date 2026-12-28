"""Authentication endpoints: login, sign-up, logout, password change, current-user lookup, and SSO sign-in.

Login establishes a server-side session and sets two cookies: an HttpOnly
``a2flow_session`` cookie carrying the opaque session token, and a readable
``a2flow_csrf`` cookie carrying the double-submit CSRF token. Both are session
cookies (no ``Max-Age``/``Expires``), so they are cleared when the browser
closes; server-side validity is governed by the sliding idle timeout.

A user who must also enter an authenticator code gets no session from
``/login``: it answers with a ``totpChallenge`` and an HttpOnly ``a2flow_totp``
cookie, which ``/login/totp`` exchanges, together with the code, for the
session cookies. With ``rememberDevice`` it also sets the HttpOnly
``a2flow_device`` cookie, which lets ``/login`` skip the code for 30 days; it
outlives the browser and signing out.

The SSO routes -- ``/sso/start``, ``/oidc/callback`` and ``/saml/acs`` -- are
browser redirects, not API calls: they answer ``302`` with no envelope, and
report every refusal as ``/login?sso_error=<code>``, keeping the page the
sign-in was to return to as ``&next=``.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from urllib.parse import quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from config import get_settings
from dependencies.auth import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AuthServiceDep,
    CurrentUserDep,
    ImpersonationServiceDep,
    RealUserDep,
    verify_csrf,
)
from dependencies.authz import require_actor_roles
from dependencies.context import ApiMetaDep
from dependencies.repository import EffectiveRoleRepositoryDep
from dependencies.service import (
    EmailVerificationServiceDep,
    OidcLoginServiceDep,
    SamlLoginServiceDep,
    SignupServiceDep,
    SsoLoginServiceDep,
    SystemSettingsServiceDep,
)
from infrastructure.captcha import CaptchaPublicConfig
from models.constraints import Password, TenantSlug
from models.response import ApiResponse
from models.tenant import SsoProtocol
from models.user import Role, User, UserRead
from repositories.effective_roles import EffectiveRoleRepository
from repositories.exceptions import ForbiddenError
from services.auth import (
    DEVICE_TTL_SECONDS,
    TOTP_CHALLENGE_TTL_SECONDS,
    AuthService,
    TotpChallenge,
)
from services.oidc_login import STATE_COOKIE_NAME as OIDC_STATE_COOKIE
from services.saml_login import STATE_COOKIE_NAME as SAML_STATE_COOKIE
from services.signup import SignupCompletion, SignupRequest
from services.sso import (
    STATE_TTL_SECONDS,
    SsoErrorCode,
    SsoLoginError,
    SsoLoginResult,
    safe_next_path,
    sign_in_origin,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

#: Cookie carrying the encrypted, password-verified sign-in that awaits its
#: authenticator code (see :class:`services.auth.TotpChallenge`).
TOTP_COOKIE_NAME = "a2flow_totp"

#: Cookie of a browser its user chose to remember, accepted by ``/login`` in
#: place of the authenticator code. One per browser: the last user to ask wins.
DEVICE_COOKIE_NAME = "a2flow_device"

#: Each protocol's state cookie: its name, the route it is scoped to, and
#: whether it must survive a cross-site request (the IdP POSTs to the SAML ACS
#: from its own page, so that cookie is ``SameSite=None``).
_STATE_COOKIES: dict[SsoProtocol, tuple[str, str, bool]] = {
    SsoProtocol.oidc: (OIDC_STATE_COOKIE, "oidc_callback", False),
    SsoProtocol.saml: (SAML_STATE_COOKIE, "saml_acs", True),
}


async def _to_read(repo: EffectiveRoleRepository, user: User) -> UserRead:
    """Project a user into its read view, resolving its group-inherited roles.

    Every response from this router carries ``groupRoles`` alongside ``roles``:
    the frontend unions the two to decide which navigation and actions to show,
    so a user whose only ``developer`` grant comes from a group must still see
    the developer UI right after signing in.

    Args:
        repo: Repository resolving the roles inherited from group membership.
        user: The user to project.

    Returns:
        The read view, carrying both direct and inherited roles.
    """
    return UserRead.from_user(
        user,
        group_roles=await repo.group_roles_for_user(user.id),
        group_ids=(await repo.group_ids_for_users([user.id])).get(user.id, []),
    )


class LoginRequest(BaseModel):
    """Credentials submitted to the login endpoint."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    username: str
    password: str
    #: Name (the URL-safe kebab-case identifier) of the tenant the user
    #: belongs to. Required to disambiguate a tenant-scoped user's username
    #: (unique only within its tenant); must be omitted for a platform-scoped
    #: user (``root``, or any other super_admin).
    tenant_name: TenantSlug | None = None


class TotpChallengeView(BaseModel):
    """What the login page asks for after the password.

    ``mode`` is ``enroll`` when the user has no authenticator app yet: the
    page then shows ``otpauth_uri`` as a QR code and ``secret`` for typing in
    by hand. Both are ``None`` in ``verify`` mode.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    mode: Literal["verify", "enroll"]
    otpauth_uri: str | None = None
    secret: str | None = None


class LoginResponse(BaseModel):
    """Response of ``POST /auth/login``: the signed-in user, or a code to ask for.

    Exactly one of ``user`` and ``totp_challenge`` is set.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    user: UserRead | None = None
    totp_challenge: TotpChallengeView | None = None


class TotpLoginRequest(BaseModel):
    """The authenticator code that completes a challenged sign-in.

    ``remember_device`` lets this browser sign in without a code for 30 days.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    code: str
    remember_device: bool = False


class SetTotpRequest(BaseModel):
    """Body submitted to turn the signed-in user's own two-factor sign-in on or off."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    enabled: bool
    password: str


class LoginOptions(BaseModel):
    """What the login page shows at the host it was opened on.

    ``tenant_name`` is set on a tenant's own subdomain of ``APP_BASE_URL``,
    whether or not that tenant exists, so the page drops its tenant field.
    ``sso`` says the page should go straight to the tenant's identity provider.
    ``signup`` says the page may offer the sign-up page: only on the main host,
    and only while sign-up is available (``SIGNUP_ENABLED`` and ``APP_BASE_URL``
    set, email delivery configured). ``captcha`` carries the public CAPTCHA
    widget configuration when sign-up is offered and CAPTCHA is enabled, or
    ``None`` otherwise. ``privacy_policy_url`` is the operator's privacy policy
    (System Settings), linked from the sign-in and sign-up pages on every host;
    ``None`` shows no link.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    tenant_name: str | None = None
    sso: bool = False
    signup: bool = False
    captcha: CaptchaPublicConfig | None = None
    privacy_policy_url: str | None = None


class SignupResponse(BaseModel):
    """The new admin, and where they sign in from now on.

    ``tenant_url`` is the tenant's own subdomain address, or ``None`` when
    ``APP_BASE_URL`` gives it none.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    user: UserRead
    tenant_name: str
    tenant_url: str | None = None


class VerifyEmailRequest(BaseModel):
    """The token from an email verification link."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    token: str


class MeResponse(BaseModel):
    """Response shape for ``GET /auth/me`` and the impersonate start/stop endpoints.

    ``user`` is the effective identity (the impersonation target, while one
    is active). ``impersonated_by`` is the real, session-authenticated actor
    when it differs from ``user`` -- the signal the frontend uses to render
    an "acting as" indicator and to self-heal a stale local impersonation
    selection when it comes back ``None``. ``totp_required_by_tenant`` says the
    effective user's tenant makes two-factor sign-in mandatory, so the profile
    page offers no way to turn it off. ``user_pats_allowed_by_tenant`` says
    the tenant lets its members issue themselves personal access tokens, so
    the profile page offers to.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    user: UserRead
    impersonated_by: UserRead | None = None
    totp_required_by_tenant: bool
    user_pats_allowed_by_tenant: bool = False


class ChangePasswordRequest(BaseModel):
    """Body submitted to change the signed-in user's own password."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    current_password: str
    new_password: Password


class ImpersonateRequest(BaseModel):
    """Body submitted to start impersonating another user."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    target_user_id: str


def _cookie_secure() -> bool:
    """Return whether auth cookies should carry the ``Secure`` attribute.

    Controlled by ``config.Settings.session_cookie_secure`` (the
    ``SESSION_COOKIE_SECURE`` environment variable, default ``false`` for
    local HTTP development); set it to ``true`` when serving over HTTPS.
    """
    return get_settings().session_cookie_secure


def _set_auth_cookies(
    response: Response, *, session_token: str, csrf_token: str
) -> None:
    """Set the session and CSRF cookies on the response as session cookies."""
    secure = _cookie_secure()
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_token,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    """Remove the session and CSRF cookies from the client."""
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


def _set_scoped_cookie(
    response: Response,
    name: str,
    value: str,
    *,
    max_age: int,
    path: str,
    cross_site: bool = False,
) -> None:
    """Set an HttpOnly cookie sent only to the route at ``path`` and below it.

    For the sign-in state carried between two requests (the SSO state and the
    TOTP challenge), which :func:`_delete_scoped_cookie` removes again, and for
    the remembered device.

    With ``cross_site`` the cookie is ``SameSite=None; Secure`` whatever
    ``SESSION_COOKIE_SECURE`` says: the SAML state must ride along on the
    identity provider's cross-site POST to the ACS, which a ``Lax`` cookie does
    not. Browsers accept a ``Secure`` cookie from ``http://localhost`` too.
    """
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        secure=cross_site or _cookie_secure(),
        samesite="none" if cross_site else "lax",
        path=path,
    )


def _delete_scoped_cookie(
    response: Response, name: str, *, path: str, cross_site: bool = False
) -> None:
    """Delete a cookie :func:`_set_scoped_cookie` set, with the same attributes."""
    response.delete_cookie(
        name,
        path=path,
        secure=cross_site or _cookie_secure(),
        httponly=True,
        samesite="none" if cross_site else "lax",
    )


def _totp_cookie_path(request: Request) -> str:
    """Return the path the challenge cookie is scoped to: the code route's."""
    return request.url_for("login_totp").path


@router.post("/login", response_model=ApiResponse[LoginResponse])
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    service: AuthServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[LoginResponse]:
    """Authenticate a user and start a session, returning the current user.

    On success, sets the session and CSRF cookies. A user who must also
    enter an authenticator code gets ``totpChallenge`` instead and the
    ``a2flow_totp`` cookie, to finish at ``/login/totp``, unless the
    ``a2flow_device`` cookie says they chose to remember this browser. On
    failure, raises ``UnauthorizedError`` (HTTP 401) with a generic message, or
    ``TooManyLoginAttemptsError`` (HTTP 429) once the account has too many
    recent failures.
    """
    result = await service.login(
        body.username,
        body.password,
        tenant_name=body.tenant_name,
        device_cookie=request.cookies.get(DEVICE_COOKIE_NAME, ""),
    )
    if isinstance(result, TotpChallenge):
        _set_scoped_cookie(
            response,
            TOTP_COOKIE_NAME,
            result.cookie,
            max_age=TOTP_CHALLENGE_TTL_SECONDS,
            path=_totp_cookie_path(request),
        )
        return ApiResponse(
            meta=meta,
            data=LoginResponse(
                totp_challenge=TotpChallengeView(
                    mode="enroll" if result.secret else "verify",
                    otpauth_uri=result.otpauth_uri,
                    secret=result.secret,
                )
            ),
        )
    _set_auth_cookies(
        response,
        session_token=result.session_token,
        csrf_token=result.csrf_token,
    )
    return ApiResponse(
        meta=meta,
        data=LoginResponse(user=await _to_read(effective_roles, result.user)),
    )


@router.post("/login/totp", response_model=ApiResponse[UserRead])
async def login_totp(
    body: TotpLoginRequest,
    request: Request,
    response: Response,
    service: AuthServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[UserRead]:
    """Finish a challenged sign-in with the authenticator code.

    Unguarded, like ``/login``. Sets the session and CSRF cookies and deletes
    the challenge cookie; with ``rememberDevice`` also sets the
    ``a2flow_device`` cookie. Raises ``UnauthorizedError`` (HTTP 401) when the
    challenge is missing or expired, ``InvalidTotpCodeError`` (HTTP 422) for a
    wrong or reused code, and ``TooManyLoginAttemptsError`` (HTTP 429) once
    the account has too many recent failures.
    """
    result = await service.complete_totp_login(
        request.cookies.get(TOTP_COOKIE_NAME, ""),
        body.code,
        remember_device=body.remember_device,
    )
    _set_auth_cookies(
        response,
        session_token=result.session_token,
        csrf_token=result.csrf_token,
    )
    if result.device_cookie is not None:
        _set_scoped_cookie(
            response,
            DEVICE_COOKIE_NAME,
            result.device_cookie,
            max_age=DEVICE_TTL_SECONDS,
            path=request.url_for("login").path,
        )
    _delete_scoped_cookie(response, TOTP_COOKIE_NAME, path=_totp_cookie_path(request))
    return ApiResponse(meta=meta, data=await _to_read(effective_roles, result.user))


@router.post("/signup", response_model=ApiResponse[None])
async def signup(
    body: SignupRequest,
    request: Request,
    service: SignupServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    """Mail a confirmation link for a sign-up form; nothing is created yet.

    Unguarded, like ``/login``. Raises ``ForbiddenError`` (HTTP 403) while
    sign-up is unavailable, ``CaptchaFailedError`` (HTTP 422) when CAPTCHA
    verification fails, ``TooManySignupRequestsError`` (HTTP 429) when a
    confirmation just went to the same address, and ``EmailSendError`` or
    ``CaptchaUnavailableError`` (HTTP 502) when the mail relay or CAPTCHA
    provider fails.
    """
    await service.request(
        body,
        remote_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return ApiResponse(meta=meta, data=None)


@router.post("/signup/complete", response_model=ApiResponse[SignupResponse])
async def complete_signup(
    body: SignupCompletion,
    response: Response,
    service: SignupServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[SignupResponse]:
    """Create the tenant and admin a confirmation link stands for, and sign them in.

    Unguarded. Sets the session and CSRF cookies on success; raises
    ``InvalidSignupLinkError`` (HTTP 422) for an unknown, used, or expired
    token, and ``ForbiddenError`` (HTTP 403) while ``SIGNUP_ENABLED`` is off.
    """
    result, tenant = await service.complete(body.token)
    _set_auth_cookies(
        response,
        session_token=result.session_token,
        csrf_token=result.csrf_token,
    )
    return ApiResponse(
        meta=meta,
        data=SignupResponse(
            user=await _to_read(effective_roles, result.user),
            tenant_name=tenant.name,
            tenant_url=get_settings().tenant_origin(tenant.name),
        ),
    )


@router.post("/verify-email", response_model=ApiResponse[None])
async def verify_email(
    body: VerifyEmailRequest,
    service: EmailVerificationServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    """Mark the address a verification link was mailed to as verified.

    Unguarded: the link is opened in whatever browser reads the mail, and signs
    nobody in. Raises ``InvalidEmailVerificationLinkError`` (HTTP 422) for a
    malformed or expired token, or one for an address the user no longer has.
    """
    await service.confirm(body.token)
    return ApiResponse(meta=meta, data=None)


@router.post("/logout", response_model=ApiResponse[None])
async def logout(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    _user: RealUserDep,
    _csrf: Annotated[None, Depends(verify_csrf)],
    meta: ApiMetaDep,
) -> ApiResponse[None]:
    """Revoke the current session and clear the auth cookies.

    Depends on :data:`~dependencies.RealUserDep`, not the possibly-
    impersonated ``CurrentUserDep`` -- logout must always end the real
    session regardless of any impersonation header on this request.

    Also sends ``Clear-Site-Data: "cache"`` so API responses the browser kept
    in its HTTP cache -- e.g. the design-chat history, which is sent with
    ``Cache-Control: private, no-cache`` so its polls can revalidate -- do not
    outlive the session on a shared machine. Browsers honor the header only in
    a secure context (HTTPS or localhost).
    """
    await service.logout(request.cookies.get(SESSION_COOKIE_NAME, ""))
    _clear_auth_cookies(response)
    response.headers["Clear-Site-Data"] = '"cache"'
    return ApiResponse(meta=meta, data=None)


@router.post("/password", response_model=ApiResponse[UserRead])
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    service: AuthServiceDep,
    user: CurrentUserDep,
    real_user: RealUserDep,
    _csrf: Annotated[None, Depends(verify_csrf)],
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[UserRead]:
    """Change the signed-in user's own password.

    Open while ``mustChangePassword`` is set -- this is how the user clears
    it. The calling session stays signed in; every other session of the user
    is revoked. Raises ``ForbiddenError`` (HTTP 403) while impersonating or
    for an SSO-only account, ``InvalidCurrentPasswordError`` /
    ``PasswordUnchangedError`` (HTTP 422), and ``TooManyLoginAttemptsError``
    (HTTP 429) once the account has too many recent failures.
    """
    if user.id != real_user.id:
        raise ForbiddenError("Cannot change a password while impersonating")
    updated = await service.change_password(
        real_user,
        request.cookies.get(SESSION_COOKIE_NAME, ""),
        body.current_password,
        body.new_password,
    )
    return ApiResponse(meta=meta, data=await _to_read(effective_roles, updated))


@router.put("/totp", response_model=ApiResponse[UserRead])
async def set_totp(
    body: SetTotpRequest,
    service: AuthServiceDep,
    user: CurrentUserDep,
    real_user: RealUserDep,
    _csrf: Annotated[None, Depends(verify_csrf)],
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[UserRead]:
    """Turn the signed-in user's own two-factor sign-in on or off.

    Turning it on registers the authenticator app at the next sign-in; turning
    it off forgets the app. Raises ``ForbiddenError`` (HTTP 403) while
    impersonating, for an SSO-only account, or when turning it off while the
    tenant requires it; ``InvalidCurrentPasswordError`` (HTTP 422) for a wrong
    password, and ``TooManyLoginAttemptsError`` (HTTP 429) once the account
    has too many recent failures.
    """
    if user.id != real_user.id:
        raise ForbiddenError("Cannot change two-factor sign-in while impersonating")
    updated = await service.set_totp(real_user, body.password, body.enabled)
    return ApiResponse(meta=meta, data=await _to_read(effective_roles, updated))


async def _me(
    repo: EffectiveRoleRepository,
    auth: AuthService,
    user: User,
    impersonated_by: User | None,
) -> MeResponse:
    """Build the :class:`MeResponse` every identity route returns.

    Args:
        repo: Repository resolving group-inherited roles.
        auth: The auth service, which says whether the tenant requires 2FA.
        user: The effective user.
        impersonated_by: The real actor while impersonating, else ``None``.
    """
    return MeResponse(
        user=await _to_read(repo, user),
        impersonated_by=await _to_read(repo, impersonated_by)
        if impersonated_by
        else None,
        totp_required_by_tenant=await auth.totp_required(user),
        user_pats_allowed_by_tenant=await auth.user_pats_allowed(user),
    )


@router.get("/me", response_model=ApiResponse[MeResponse])
async def me(
    user: CurrentUserDep,
    real_user: RealUserDep,
    service: AuthServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    meta: ApiMetaDep,
) -> ApiResponse[MeResponse]:
    """Return the currently authenticated (effective) user.

    ``impersonated_by`` is set whenever the real actor differs from the
    effective user, i.e. an impersonation is active.
    """
    actor = real_user if real_user.id != user.id else None
    return ApiResponse(meta=meta, data=await _me(effective_roles, service, user, actor))


@router.post("/impersonate", response_model=ApiResponse[MeResponse])
async def start_impersonation(
    body: ImpersonateRequest,
    actor: RealUserDep,
    service: ImpersonationServiceDep,
    auth: AuthServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    _role: Annotated[None, Depends(require_actor_roles(Role.admin))],
    _csrf: Annotated[None, Depends(verify_csrf)],
    meta: ApiMetaDep,
) -> ApiResponse[MeResponse]:
    """Start impersonating another user, recording the audit event.

    Gated by :func:`~dependencies.require_actor_roles` (checked against the
    real actor, not any already-active impersonation) rather than the
    ordinary ``require_roles`` -- see that dependency's docstring.
    """
    target = await service.start(actor=actor, target_user_id=body.target_user_id)
    return ApiResponse(meta=meta, data=await _me(effective_roles, auth, target, actor))


@router.delete("/impersonate", response_model=ApiResponse[MeResponse])
async def stop_impersonation(
    actor: RealUserDep,
    service: ImpersonationServiceDep,
    auth: AuthServiceDep,
    effective_roles: EffectiveRoleRepositoryDep,
    _csrf: Annotated[None, Depends(verify_csrf)],
    meta: ApiMetaDep,
) -> ApiResponse[MeResponse]:
    """Stop impersonating, closing the open audit event.

    A no-op, never an error, if no impersonation is currently open for the
    real actor -- so a client can always safely call this regardless of its
    own local state.
    """
    await service.stop(actor=actor)
    return ApiResponse(meta=meta, data=await _me(effective_roles, auth, actor, None))


def _origin(url: str) -> tuple[str, str, int | None]:
    """Return the ``(scheme, host, port)`` of ``url``, with the default port filled in."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port or {"http": 80, "https": 443}.get(scheme)
    return scheme, (parts.hostname or "").lower(), port


def _sso_error(code: SsoErrorCode, next_path: str = "/") -> str:
    """Return the login-page URL that shows the toast for ``code``.

    Args:
        code: The public reason for the refusal.
        next_path: The page the sign-in was to return to, kept on the login
            page so signing in again still ends there; anything that is not a
            path on this site is dropped.
    """
    url = f"/login?sso_error={quote(code.value)}"
    safe = safe_next_path(next_path)
    return url if safe == "/" else f"{url}&next={quote(safe, safe='')}"


@router.get("/login-options", response_model=ApiResponse[LoginOptions])
async def login_options(
    host: str,
    service: SsoLoginServiceDep,
    signup_service: SignupServiceDep,
    system_settings: SystemSettingsServiceDep,
    meta: ApiMetaDep,
) -> ApiResponse[LoginOptions]:
    """Tell the login page at ``host`` which tenant it signs in to, and how.

    Unguarded. The host comes as a parameter rather than from the ``Host``
    header, which a development rewrite proxy replaces.

    Args:
        host: The hostname the browser shows, without a port.
        service: The sign-in service.
        signup_service: Says whether sign-up is available.
        system_settings: Supplies the privacy policy address.
        meta: The envelope's request metadata.
    """
    tenant_name = get_settings().tenant_from_host(host)
    sso = tenant_name is not None and await service.sso_enabled(tenant_name)
    signup = tenant_name is None and await signup_service.available()
    captcha = await system_settings.public_captcha() if signup else None
    return ApiResponse(
        meta=meta,
        data=LoginOptions(
            tenant_name=tenant_name,
            sso=sso,
            signup=signup,
            captcha=captcha,
            privacy_policy_url=await system_settings.privacy_policy_url(),
        ),
    )


@router.get(
    "/sso/start",
    status_code=302,
    response_class=RedirectResponse,
    responses={
        302: {"description": "Redirect to the identity provider or login page."}
    },
)
async def sso_start(
    request: Request,
    service: SsoLoginServiceDep,
    tenant: str = "",
    hop: str | None = None,
    subdomain: bool = False,
    next: str = "/",  # noqa: A002 -- the query parameter's public name
) -> RedirectResponse:
    """Begin an SSO sign-in for the tenant named ``tenant``, over its protocol.

    Unguarded browser redirect (no envelope). The sign-in ends where it
    started: on ``app_base_url``, or -- with ``subdomain`` -- on the tenant's
    own subdomain of it, so the session cookie lands on the host the user is
    on. If that origin is another origin than this request's, the browser is
    first sent to the same path on that origin, so the state cookie is set where
    the identity provider will return to. That hop happens at most once: it adds
    ``hop=1`` to the query, and a request carrying ``hop`` skips the origin
    comparison, so a backend that never sees the public origin (no trusted proxy
    headers) costs one extra redirect rather than a redirect loop. Otherwise it is sent to the identity
    provider with the encrypted state cookie, scoped to the OIDC callback or
    SAML ACS path.
    A request the browser marks ``Sec-Fetch-Site: cross-site`` is refused the
    same way, so another site cannot sign a visitor in to an account it chose.
    Every failure -- including an unexpected one -- redirects to the login page
    with ``sso_error=unavailable``, which never reveals whether a tenant exists.

    Args:
        request: The incoming request.
        service: The sign-in service.
        tenant: The tenant name typed on the login screen.
        hop: Marker set by the origin redirect; its presence disables a second one.
        subdomain: Set by the login page of a tenant's own subdomain.
        next: The page to return to once signed in; anything that is not a
            path on this site becomes ``/``.
    """
    if request.headers.get("sec-fetch-site") == "cross-site":
        return RedirectResponse(
            _sso_error(SsoErrorCode.unavailable, next), status_code=302
        )
    try:
        base_url = sign_in_origin(tenant, subdomain)
        if subdomain and base_url is None:
            # Not a valid tenant name, so not a host to send the browser to.
            return RedirectResponse(
                _sso_error(SsoErrorCode.unavailable, next), status_code=302
            )
        if (
            hop is None
            and base_url
            and _origin(base_url) != _origin(str(request.base_url))
        ):
            parts = urlsplit(base_url)
            query = urlencode([*request.query_params.multi_items(), ("hop", "1")])
            target = f"{parts.scheme}://{parts.netloc}{request.url.path}?{query}"
            return RedirectResponse(target, status_code=302)
        begun = await service.start(tenant, on_subdomain=subdomain, next_path=next)
    except SsoLoginError as exc:
        return RedirectResponse(_sso_error(exc.code, next), status_code=302)
    except Exception:
        logger.exception("Unexpected error starting an SSO sign-in")
        return RedirectResponse(
            _sso_error(SsoErrorCode.unavailable, next), status_code=302
        )
    response = RedirectResponse(begun.authorization_url, status_code=302)
    name, route, cross_site = _STATE_COOKIES[begun.protocol]
    _set_scoped_cookie(
        response,
        name,
        begun.state_cookie,
        max_age=STATE_TTL_SECONDS,
        path=request.url_for(route).path,
        cross_site=cross_site,
    )
    return response


async def _finish_sso(
    request: Request,
    protocol: SsoProtocol,
    complete: Callable[[str | None], Awaitable[SsoLoginResult]],
    next_path_of: Callable[[str | None], str],
    status_code: int,
) -> RedirectResponse:
    """Finish an SSO sign-in from the identity provider's return, over ``protocol``.

    On success sets the session and CSRF cookies and redirects to the page the
    sign-in started from; on any refusal -- including an unexpected error,
    logged under the request id -- redirects to ``/login?sso_error=<code>``,
    with the ``next`` page read back from the state cookie when it is readable.
    The state cookie is always deleted.

    Args:
        request: The incoming request.
        protocol: The protocol, which names the state cookie.
        complete: Finishes the sign-in from the state cookie, if sent.
        next_path_of: Reads the return page from the state cookie.
        status_code: The redirect status.
    """
    name, route, cross_site = _STATE_COOKIES[protocol]
    state_cookie = request.cookies.get(name)
    try:
        result = await complete(state_cookie)
        response = RedirectResponse(result.next_path, status_code=status_code)
        _set_auth_cookies(
            response,
            session_token=result.session_token,
            csrf_token=result.csrf_token,
        )
    except SsoLoginError as exc:
        response = RedirectResponse(
            _sso_error(exc.code, next_path_of(state_cookie)), status_code=status_code
        )
    except Exception:
        logger.exception("Unexpected error completing an SSO sign-in over %s", protocol)
        response = RedirectResponse(
            _sso_error(SsoErrorCode.failed, next_path_of(state_cookie)),
            status_code=status_code,
        )
    _delete_scoped_cookie(
        response, name, path=request.url_for(route).path, cross_site=cross_site
    )
    return response


@router.get(
    "/oidc/callback",
    status_code=302,
    response_class=RedirectResponse,
    responses={302: {"description": "Redirect to the app or login page."}},
)
async def oidc_callback(
    request: Request,
    service: OidcLoginServiceDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Finish an OpenID Connect sign-in from the identity provider's redirect.

    Unguarded browser redirect (no envelope), answered by :func:`_finish_sso`:
    to the page the sign-in started from (``/`` unless :func:`sso_start` was
    given ``next``), or to ``/login?sso_error=<code>``.

    Args:
        request: The incoming request.
        service: The sign-in service.
        code: The authorization code.
        state: The ``state`` echoed by the identity provider.
        error: Set when the identity provider refused the sign-in.
    """
    return await _finish_sso(
        request,
        SsoProtocol.oidc,
        lambda cookie: service.complete(
            state_cookie=cookie, state=state, code=code, error=error
        ),
        service.next_path_of,
        302,
    )


@router.post(
    "/saml/acs",
    status_code=303,
    response_class=RedirectResponse,
    responses={303: {"description": "Redirect to the app or login page."}},
)
async def saml_acs(
    request: Request,
    service: SamlLoginServiceDep,
    saml_response: Annotated[str | None, Form(alias="SAMLResponse")] = None,
) -> RedirectResponse:
    """Finish a SAML sign-in from the ``SAMLResponse`` the identity provider POSTs.

    The Assertion Consumer Service. Unguarded browser redirect (303, no envelope),
    answered by :func:`_finish_sso` like :func:`oidc_callback`. The state cookie
    is the only thing binding the response to this browser, so a response
    the identity provider sends unasked (IdP-initiated) is refused.

    Args:
        request: The incoming request.
        service: The SAML sign-in service.
        saml_response: The base64 ``SAMLResponse`` form field.
    """
    return await _finish_sso(
        request,
        SsoProtocol.saml,
        lambda cookie: service.complete(
            state_cookie=cookie, saml_response=saml_response
        ),
        service.next_path_of,
        303,  # the browser follows a POST's redirect with a GET
    )
