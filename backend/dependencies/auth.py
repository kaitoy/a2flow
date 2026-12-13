"""Authentication and CSRF FastAPI dependencies.

``get_current_user`` resolves the *effective* user for the current request --
the real session-cookie identity, unless a valid impersonation is active (see
:data:`IMPERSONATE_HEADER_NAME` below), in which case it's the impersonation
target. Attaching it as a router dependency turns every route in that router
into an authenticated endpoint; because nearly everything in this app
(authorization checks, tenant scoping via ``CurrentTenantIdDep``, and audit
fields via ``CurrentUserIdDep``) is derived from ``CurrentUserDep``, this is
the single point through which impersonation transparently applies
everywhere else with no further code changes. ``verify_csrf`` enforces the
double-submit cookie defense on state-changing requests. Both are applied to
the resource routers in :mod:`routers` and are easy to override in tests via
``app.dependency_overrides``.

``RealUserDep`` resolves the real, session-cookie identity only, ignoring any
impersonation header -- used where a request must always act on the actual
logged-in user regardless of impersonation state: ``dependencies.authz``'s
``require_actor_roles`` (the impersonate start/stop routes' role gate -- see
that module's docstring for why gating those routes with the ordinary,
``CurrentUserDep``-based ``require_roles`` would lock an impersonating admin
out of ever stopping), ``POST /auth/logout``, and ``GET /auth/me``'s
``impersonated_by`` field.

A request may instead carry a personal access token in
:data:`PAT_HEADER_NAME` (see :mod:`models.personal_access_token`).
:func:`get_session_user` then resolves the token's owner in place of the
session user, so every role check, tenant scope and access-control tag below
applies to the token unchanged; what is particular to a token is handled here
too: :func:`get_session_user` enforces its scopes, :func:`verify_csrf` skips
the double-submit check (a header a cross-site page cannot set is no
ambient credential), :func:`get_current_user` ignores the impersonation header,
and :func:`require_password_changed` lets the owner through. ``auth`` is not
a grantable resource, so the ``/auth`` routes stay cookie-only.

An invalid/stale impersonation header (target since disabled, promoted, or
the impersonation already stopped elsewhere) is never treated as an error --
it silently falls back to the real user. The frontend persists its
impersonation selection to ``localStorage`` and attaches it starting with the
very first ``/auth/me`` call on page load; raising here would fail that call
and boot a legitimate admin all the way out to the login page over a merely
stale local selection, not just out of impersonation.

``get_auth_service``/``AuthServiceDep`` and
``get_impersonation_service``/``ImpersonationServiceDep`` are defined here,
not in :mod:`dependencies.service`, and built directly from
:mod:`repositories` rather than from ``dependencies.repository``'s
``UserRepositoryDep``/``AuthSessionRepositoryDep`` aliases.
``dependencies.repository`` imports ``CurrentTenantIdDep`` from this module to
scope its tenant-aware repository factories; importing
``dependencies.service`` here (which itself imports ``dependencies.repository``)
would close that into a circular import.
"""

import secrets
from collections.abc import Mapping
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.database import get_session
from models.personal_access_token import scope_allows
from models.user import Role, User, has_any_role
from repositories.auth_session import SqlAuthSessionRepository
from repositories.effective_roles import SqlEffectiveRoleRepository
from repositories.exceptions import (
    CsrfError,
    ForbiddenError,
    PasswordChangeRequiredError,
)
from repositories.impersonation_event import SqlImpersonationEventRepository
from repositories.login_failure import SqlLoginFailureRepository
from repositories.personal_access_token_auth import (
    SqlPersonalAccessTokenAuthRepository,
)
from repositories.tenant import SqlTenantRepository
from repositories.user import SqlUserRepository
from services.auth import AuthService
from services.impersonation import ImpersonationService
from services.personal_access_token import authenticate_personal_access_token

#: Name of the HttpOnly cookie carrying the opaque session token.
SESSION_COOKIE_NAME = "a2flow_session"
#: Name of the readable cookie carrying the double-submit CSRF token.
CSRF_COOKIE_NAME = "a2flow_csrf"
#: Header the client must echo the CSRF cookie value in on unsafe requests.
CSRF_HEADER_NAME = "X-CSRF-Token"
#: HTTP methods that do not require CSRF validation.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
#: Header a platform-scoped (super_admin) caller must send to select which
#: tenant to act within ("act as tenant X"). Distinct from the test-only
#: ``X-User-Tenant-Id`` header in ``tests/conftest.py``, which controls the
#: synthetic test user's own ``tenant_id``, not a super_admin's selected tenant.
TENANT_HEADER_NAME = "X-Tenant-Id"
#: Reserved :data:`TENANT_HEADER_NAME` value meaning "no single tenant --
#: browse across every tenant", honoured by :func:`get_current_tenant_scope`
#: only for a platform-scoped caller on a :data:`SAFE_METHODS` request, so it
#: can never reach a create/update/delete path.
ALL_TENANTS_SENTINEL = "__all__"
#: Header naming the user id to impersonate. Re-validated by
#: :func:`get_current_user` on every request that carries it, not just when
#: impersonation starts -- see the module docstring.
IMPERSONATE_HEADER_NAME = "X-Impersonate-User-Id"
#: Header carrying a personal access token, in place of the session cookie.
PAT_HEADER_NAME = "X-A2FLOW-ACCESS-TOKEN"
#: Path every resource route is mounted under; the segment after it names the
#: resource a token scope grants (see :func:`_require_pat_scope`).
_API_PREFIX = "/api/v1/"

#: Local duplicate of ``dependencies.repository.DBSessionDep``. FastAPI caches
#: dependency results by the underlying callable (``get_session``), so this
#: resolves to the same per-request session as the alias in that module -- it
#: is redefined here only to avoid importing ``dependencies.repository``.
_DbSessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_auth_service(db: _DbSessionDep) -> AuthService:
    """Create an AuthService wiring its user, session, tenant, and throttle repositories."""
    return AuthService(
        SqlUserRepository(db),
        SqlAuthSessionRepository(db),
        SqlTenantRepository(db),
        SqlLoginFailureRepository(db),
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_impersonation_service(db: _DbSessionDep) -> ImpersonationService:
    """Create an ImpersonationService wiring the audit-trail, user, and role repositories."""
    return ImpersonationService(
        SqlImpersonationEventRepository(db),
        SqlUserRepository(db),
        SqlEffectiveRoleRepository(db),
    )


ImpersonationServiceDep = Annotated[
    ImpersonationService, Depends(get_impersonation_service)
]


def _uses_pat(request: Request) -> bool:
    """Return whether the request authenticates with a personal access token."""
    return PAT_HEADER_NAME in request.headers


def _require_pat_scope(request: Request, scopes: Mapping[str, str]) -> None:
    """Refuse a personal-access-token request outside the token's scopes.

    The resource is the path segment after ``/api/v1/``, and the access is
    ``read`` for a :data:`SAFE_METHODS` request and ``write`` otherwise; the
    token must grant it (see :func:`models.personal_access_token.scope_allows`).
    Checked wherever a request is authenticated, so every route is covered --
    a router added later, and the ``/auth`` routes, which no token can be
    granted -- without naming any of them.

    A read made with ``POST`` (``POST /users/resolve-names``) therefore needs
    ``write``: the method is all this check can see.

    Args:
        request: The incoming request, whose path and method decide.
        scopes: The token's resource-to-access map.

    Raises:
        ForbiddenError: If the token does not grant this resource and access.
    """
    # The concrete path, not the matched route's template: an included
    # router's route does not carry the ``/api/v1`` prefix. The resource
    # segment is never a path parameter, so the two agree on it.
    _, _, rest = request.url.path.partition(_API_PREFIX)
    resource = rest.split("/", 1)[0]
    write = request.method not in SAFE_METHODS
    if not scope_allows(scopes, resource, write=write):
        access = "write" if write else "read"
        raise ForbiddenError(
            f"This personal access token does not grant {access} access to {resource}"
        )


async def get_session_user(
    request: Request, auth_service: AuthServiceDep, db: _DbSessionDep
) -> User:
    """Resolve and return the real, authenticated user.

    With :data:`PAT_HEADER_NAME` present, the user is the owner of that
    personal access token, and the request must lie within the token's
    scopes (:func:`_require_pat_scope`); the session cookie is not looked at,
    so a bad token is a 401 even in a signed-in browser. Otherwise reads the session cookie and validates it
    through the :class:`AuthService` (which also slides the idle timeout).
    Unlike :func:`get_current_user`, this is never affected by an
    impersonation header -- see the module docstring for where that
    distinction matters.

    Args:
        request: The incoming request, used to read the token or the cookie.
        auth_service: Service that validates the session token.
        db: Database session used to look a personal access token up.

    Returns:
        The real, authenticated user.

    Raises:
        UnauthorizedError: If the token is unknown, expired, or its owner
            disabled, or, without a token, no valid, unexpired session is present.
        ForbiddenError: If the token does not grant this request.
    """
    if _uses_pat(request):
        user, pat = await authenticate_personal_access_token(
            SqlPersonalAccessTokenAuthRepository(db),
            request.headers[PAT_HEADER_NAME].strip(),
        )
        # Read back from JSON, the stored keys and values are plain strings.
        _require_pat_scope(request, cast(Mapping[str, str], pat.scopes))
        request.state.session_user = user
        return user
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    user = await auth_service.authenticate(token)
    request.state.session_user = user
    return user


RealUserDep = Annotated[User, Depends(get_session_user)]


def require_password_changed(request: Request, user: RealUserDep) -> None:
    """Refuse the request while the real user must change an admin-chosen password.

    Attached to every resource router (:mod:`routers`), so the ``/auth``
    routes -- ``/me``, ``/logout``, and ``/password`` itself -- stay open. It
    checks the real user, not the effective one, so an admin impersonating a
    user who has yet to change their password is not locked out.

    A request made with a personal access token passes: the token was issued
    deliberately, and the user may not even be able to sign in to change it.

    Args:
        request: The incoming request, to tell a token request apart.
        user: The real, authenticated user.

    Raises:
        PasswordChangeRequiredError: If ``user.must_change_password`` is set.
    """
    if user.must_change_password and not _uses_pat(request):
        raise PasswordChangeRequiredError()


async def get_current_user(
    request: Request,
    session_user: RealUserDep,
    impersonation_service: ImpersonationServiceDep,
) -> User:
    """Resolve and return the *effective* user for the current request.

    Returns the real session user unchanged, unless the request carries
    :data:`IMPERSONATE_HEADER_NAME` naming a user the real session user has an
    open, still-valid impersonation of -- see the module docstring for why an
    invalid header falls back to the real user instead of raising, and why
    nearly every other authorization/tenant-scoping/audit-field concern in the
    app composes with impersonation for free by depending on this instead of
    :data:`RealUserDep`.

    Args:
        request: The incoming request, used to read the impersonation header.
        session_user: The real, session-authenticated user.
        impersonation_service: Service that validates and resolves an active
            impersonation.

    Returns:
        The effective user: the impersonation target if one is active and
        valid, otherwise ``session_user``.
    """
    target_id = request.headers.get(IMPERSONATE_HEADER_NAME, "").strip()
    if not target_id or _uses_pat(request):
        request.state.user = session_user
        return session_user
    effective = await impersonation_service.resolve_effective_user(
        actor=session_user, target_user_id=target_id
    )
    request.state.user = effective
    return effective


CurrentUserDep = Annotated[User, Depends(get_current_user)]


async def get_effective_roles(
    user: CurrentUserDep, db: _DbSessionDep
) -> frozenset[str]:
    """Return the effective roles of the user this request acts as.

    The effective roles are the user's direct grants (``users.roles``) unioned
    with the roles of every group they belong to (see
    :mod:`repositories.effective_roles`). Nothing is cached: the membership
    lookup runs once per request -- FastAPI caches dependency results by
    callable -- so removing someone from a group takes effect immediately.

    This, not :data:`CurrentUserDep`, is what authorization checks consume; see
    :func:`models.user.has_any_role` for why role checks take a role collection
    instead of a ``User``.

    Args:
        user: The effective user resolved by :func:`get_current_user`.
        db: Database session used to resolve group memberships.

    Returns:
        The roles to authorize this request against.
    """
    repo = SqlEffectiveRoleRepository(db)
    return await repo.effective_roles_for_user(user.id, user.roles or [])


EffectiveRolesDep = Annotated[frozenset[str], Depends(get_effective_roles)]


async def get_access_tag_ids(
    user: CurrentUserDep, roles: EffectiveRolesDep, db: _DbSessionDep
) -> frozenset[str] | None:
    """Return the tag ids the request's user holds through their groups, for access control.

    A record labelled with access-control tags (:mod:`models.tag`) is visible
    only when this set covers every one of them; the tenant-scoped repository
    factories in :mod:`dependencies.repository` hand the set to each taggable
    repository, which folds the predicate into its queries next to the tenant
    one. ``None`` means "no restriction" -- returned for an ``admin`` (a
    deliberate policy choice: an admin manages every taggable resource and
    should never be locked out of one by a tag) and for a ``super_admin``
    (who is additionally platform-scoped and therefore can never be a group
    member, so would otherwise be locked out of every access-controlled
    record regardless of policy). That mirrors how ``CurrentTenantScopeDep``
    uses ``None`` for the all-tenants read.

    Like :func:`get_effective_roles`, nothing is cached beyond the request,
    so a membership or group-tag change takes effect on the next request.

    Args:
        user: The effective user resolved by :func:`get_current_user`.
        roles: The user's effective roles, to detect the ``admin``/``super_admin`` bypass.
        db: Database session used to resolve group tags.

    Returns:
        The tag ids the user's groups carry, or ``None`` for an admin or super admin.
    """
    if has_any_role(roles, Role.admin):
        return None
    return await SqlEffectiveRoleRepository(db).group_tag_ids_for_user(user.id)


AccessTagIdsDep = Annotated[frozenset[str] | None, Depends(get_access_tag_ids)]


async def get_actor_effective_roles(
    user: RealUserDep, db: _DbSessionDep
) -> frozenset[str]:
    """Return the effective roles of the *real* session user, ignoring impersonation.

    The :data:`EffectiveRolesDep` counterpart of :data:`RealUserDep`, used only
    by ``dependencies.authz.require_actor_roles`` on the impersonate
    start/stop routes -- see that module's docstring for why those two routes
    must not resolve their role check against the impersonation target.

    Args:
        user: The real, session-authenticated user.
        db: Database session used to resolve group memberships.

    Returns:
        The real actor's effective roles.
    """
    repo = SqlEffectiveRoleRepository(db)
    return await repo.effective_roles_for_user(user.id, user.roles or [])


ActorEffectiveRolesDep = Annotated[frozenset[str], Depends(get_actor_effective_roles)]


def get_current_user_id(user: CurrentUserDep) -> str:
    """Return the authenticated user's ID, resolved from the session cookie.

    Args:
        user: The user resolved by :func:`get_current_user`.

    Returns:
        The authenticated user's ID.
    """
    return user.id


CurrentUserIdDep = Annotated[str, Depends(get_current_user_id)]


def get_current_tenant_id(user: CurrentUserDep, request: Request) -> str:
    """Return the tenant id the current request is scoped to.

    A tenant-scoped user (``tenant_id is not None``) is always scoped to
    their own tenant -- the :data:`TENANT_HEADER_NAME` header is ignored for
    them, so a tenant-scoped caller can never escalate into another tenant by
    sending it. A platform-scoped caller (``tenant_id is None`` -- a
    super_admin, or the seeded system user) has no tenant of their own, so
    the tenant to act within is instead read from that header: the frontend's
    tenant switcher sets it from the super_admin's active tenant selection,
    letting them act as any one tenant at a time.

    Args:
        user: The user resolved by :func:`get_current_user`.
        request: The incoming request, used to read :data:`TENANT_HEADER_NAME`
            for a platform-scoped caller.

    Returns:
        The tenant id this request is scoped to.

    Raises:
        ForbiddenError: If the caller is platform-scoped and the header is
            missing or empty. There is no implicit "see everything" fallback
            and no server-side default tenant. Also raised if the header is
            :data:`ALL_TENANTS_SENTINEL` -- this dependency backs write
            routes, which always require one concrete tenant; use
            :func:`get_current_tenant_scope` for a read route that may run
            across every tenant.
    """
    if user.tenant_id is not None:
        return user.tenant_id
    tenant_id = request.headers.get(TENANT_HEADER_NAME, "").strip()
    if not tenant_id:
        raise ForbiddenError(
            f"Select a tenant to act as via the {TENANT_HEADER_NAME} header"
        )
    if tenant_id == ALL_TENANTS_SENTINEL:
        raise ForbiddenError(
            "This operation requires a specific tenant; select one instead of All Tenants"
        )
    return tenant_id


CurrentTenantIdDep = Annotated[str, Depends(get_current_tenant_id)]


def get_current_tenant_scope(user: CurrentUserDep, request: Request) -> str | None:
    """Return the tenant id the request is scoped to, or ``None`` for all tenants.

    Identical to :func:`get_current_tenant_id` except that on a *safe* request
    (``GET``/``HEAD``/``OPTIONS``) a platform-scoped caller may send
    :data:`ALL_TENANTS_SENTINEL` to browse across every tenant at once,
    signaled here by returning ``None``. A mutating request still goes through
    the strict rule, so a write can never run with no concrete tenant
    selected -- the method decides, not the route, which is what lets every
    repository factory depend on this one function.

    Args:
        user: The user resolved by :func:`get_current_user`.
        request: The incoming request, used to read :data:`TENANT_HEADER_NAME`
            for a platform-scoped caller and to tell a read from a write.

    Returns:
        The tenant id this request is scoped to, or ``None`` to mean "every
        tenant" (only reachable for a platform-scoped caller on a safe method).

    Raises:
        ForbiddenError: If the caller is platform-scoped and the header is
            missing or empty. There is no implicit "see everything" fallback
            and no server-side default tenant -- "all tenants" must be
            selected explicitly via :data:`ALL_TENANTS_SENTINEL`. Also raised
            when a mutating request names the sentinel.
    """
    if (
        user.tenant_id is None
        and request.method in SAFE_METHODS
        and request.headers.get(TENANT_HEADER_NAME, "").strip() == ALL_TENANTS_SENTINEL
    ):
        return None
    return get_current_tenant_id(user, request)


CurrentTenantScopeDep = Annotated[str | None, Depends(get_current_tenant_scope)]


async def verify_csrf(request: Request) -> None:
    """Enforce the double-submit CSRF defense on state-changing requests.

    Safe (read-only) methods pass through, and so does a request carrying a
    personal access token: that credential is a header a cross-site page cannot
    set, and :func:`get_session_user` has already rejected an invalid one, so
    there is no ambient cookie authority to forge. For unsafe methods the request must
    carry a non-empty ``X-CSRF-Token`` header equal to the CSRF cookie value;
    the comparison is constant-time.

    Args:
        request: The incoming request.

    Raises:
        CsrfError: If the header is missing or does not match the cookie.
    """
    if request.method in SAFE_METHODS or _uses_pat(request):
        return
    cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
    header = request.headers.get(CSRF_HEADER_NAME, "")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise CsrfError()
