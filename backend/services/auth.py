"""Authentication use-case service: login, session validation, and logout.

Sessions are server-side: a random opaque token is handed to the browser in a
cookie and only its hash is stored. Validity is governed by a sliding idle
timeout (``config.Settings.session_idle_timeout_seconds``, default 8 hours):
a successful :meth:`AuthService.authenticate` refreshes the session's
last-active time, and a session left idle past the window is revoked and
rejected. The refresh is written at most once per :data:`TOUCH_INTERVAL` (or
half the idle timeout, if that is shorter) rather than on every request, so
the frontend's polling does not turn every authenticated read into a write on
the primary; a session can therefore expire up to that much earlier than its
last request plus the idle timeout. A session whose browser never comes back
is not presented again, so every login also deletes the sessions already past
the window.

Failed logins are throttled per submitted account -- by the limit and lockout
time its tenant sets (``Tenant.login_max_failures`` /
``Tenant.login_lockout_minutes``, the ``models.tenant`` defaults for a
platform-scoped account or an unknown tenant). The counts live in the
``login_failures`` table, so every replica enforces the same limit. A wrong
current password in :meth:`AuthService.change_password` counts the same way.
Each attempt is recorded as a failure *before* its password is checked and
only then compared against the limit (:meth:`AuthService._reserve_attempt`):
a check that ran first and recorded afterwards would let every request of a
simultaneous burst see the count from before the burst, since the bcrypt round
between the two takes hundreds of milliseconds.

Two-factor sign-in: a password login by a user with ``User.totp_enabled``, or
of a tenant with ``Tenant.require_totp``, does not start a session. It returns
a :class:`TotpChallenge` instead, whose encrypted, short-lived cookie the
router hands back to the browser;
:meth:`AuthService.complete_totp_login` then checks the code and starts the
session. A user with no authenticator app yet gets a fresh secret in the
challenge and registers it with that first code. The failure the password
attempt reserved is only cleared once the code is accepted too, and every
code attempt reserves one of its own, so knowing the password does not reset
the count a code guesser runs into. A browser the user chose to remember with
its code carries a device cookie that stands in for the code for
:data:`DEVICE_TTL_SECONDS` (:meth:`AuthService._device_remembered`); nothing is
stored, and the cookie stops working once the user's password or authenticator
app changes. SSO sign-ins (:meth:`AuthService.start_session`
called by :mod:`services.oidc_login`) skip the second factor: the identity
provider owns that.

Every bcrypt call runs in a worker thread: one costs hundreds of milliseconds
of CPU, and on the event loop it would stall every other request and stream
this process is serving.
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from config import get_settings
from infrastructure import totp
from infrastructure.auth_tokens import generate_token, hash_token
from infrastructure.password import (
    burn_password_check,
    hash_password,
    verify_password,
)
from infrastructure.secret_cipher import get_secret_cipher
from models.tenant import (
    DEFAULT_LOGIN_LOCKOUT_MINUTES,
    DEFAULT_LOGIN_MAX_FAILURES,
    MAX_LOGIN_LOCKOUT_MINUTES,
    Tenant,
)
from models.user import User, UserUpdate
from repositories.auth_session import AuthSessionRepository
from repositories.exceptions import (
    ForbiddenError,
    InvalidCurrentPasswordError,
    InvalidTotpCodeError,
    PasswordUnchangedError,
    TooManyLoginAttemptsError,
    UnauthorizedError,
)
from repositories.login_failure import LoginFailureRepository
from repositories.tenant import TenantRepository
from repositories.user import UserRepository

#: The longest a session's stored ``last_active_at`` may lag behind its latest
#: request before :meth:`AuthService.authenticate` writes it again.
TOUCH_INTERVAL = timedelta(minutes=5)
#: Seconds a password-verified sign-in waits for its TOTP code.
TOTP_CHALLENGE_TTL_SECONDS = 300
#: Seconds a remembered browser signs in without a TOTP code (30 days).
DEVICE_TTL_SECONDS = 30 * 24 * 60 * 60

#: Purpose of each cookie sealed here (:func:`_seal`).
_CHALLENGE_PURPOSE = "totp-challenge"
_DEVICE_PURPOSE = "remembered-device"


@dataclass
class LoginResult:
    """Outcome of a successful login.

    Attributes:
        user: The authenticated user.
        session_token: The raw session token to set in the session cookie.
        csrf_token: The CSRF token to set in the readable double-submit cookie.
        device_cookie: The value of the cookie that remembers this browser, or
            ``None`` when the user did not ask for that.
    """

    user: User
    session_token: str
    csrf_token: str
    device_cookie: str | None = None


@dataclass
class TotpChallenge:
    """A password login that still needs an authenticator code.

    Attributes:
        cookie: The challenge cookie's value: Fernet ciphertext under the
            master key, which :meth:`AuthService.complete_totp_login` accepts
            for :data:`TOTP_CHALLENGE_TTL_SECONDS`.
        secret: A new base32 secret when the user has no authenticator app
            yet, for them to register; ``None`` when they have one.
        otpauth_uri: ``secret`` as the URI an authenticator app scans, or
            ``None`` with it.
    """

    cookie: str
    secret: str | None = None
    otpauth_uri: str | None = None


class AuthService:
    """Application service orchestrating authentication and session lifecycle."""

    def __init__(
        self,
        users: UserRepository,
        sessions: AuthSessionRepository,
        tenants: TenantRepository,
        login_failures: LoginFailureRepository,
    ) -> None:
        """Initialize the service.

        Args:
            users: Repository for user lookups and credential checks.
            sessions: Repository for login-session persistence.
            tenants: Repository used to resolve a submitted tenant name at login.
            login_failures: Repository counting recent failed logins for
                throttling.
        """
        self._users = users
        self._sessions = sessions
        self._tenants = tenants
        self._login_failures = login_failures

    def _idle_timeout(self) -> timedelta:
        """Return the configured sliding idle timeout as a ``timedelta``."""
        seconds = get_settings().session_idle_timeout_seconds
        return timedelta(seconds=max(seconds, 1))

    async def login(
        self,
        username: str,
        password: str,
        *,
        tenant_name: str | None = None,
        device_cookie: str = "",
    ) -> LoginResult | TotpChallenge:
        """Verify credentials and create a new login session.

        A user who must also enter a TOTP code (:meth:`totp_required`) gets a
        :class:`TotpChallenge` instead of a session, and the failure reserved
        for this attempt stays counted until the code is accepted. A browser
        that user chose to remember is not asked for the code.

        The same generic :class:`UnauthorizedError` is raised for an unknown
        username, an unknown or disabled tenant, a wrong password, and a
        disabled or soft-deleted account, so the response never reveals which
        users or tenants exist. Every one of those failures counts against the
        submitted account -- an unknown username included, so a lockout does
        not reveal existence either. A successful login clears the count.

        Args:
            username: The submitted username.
            password: The submitted plaintext password.
            tenant_name: Name (the URL-safe kebab-case identifier) of the
                tenant the user belongs to. Required to disambiguate a
                tenant-scoped user's username (unique only within its
                tenant); must be omitted for a platform-scoped user
                (``root``, or any other super_admin).
            device_cookie: The remembered-device cookie, or empty. One that is
                not valid for this user is ignored.

        Returns:
            A :class:`LoginResult` carrying the user and the freshly minted
            session and CSRF tokens, or a :class:`TotpChallenge`.

        Raises:
            TooManyLoginAttemptsError: If the account is at its failure
                limit; raised before the password is checked.
            UnauthorizedError: If the credentials are invalid, the account
                cannot log in, or the submitted tenant is unknown or disabled.
        """
        tenant = await self._tenants.get_by_name(tenant_name) if tenant_name else None
        account_key = f"{tenant_name or ''}/{username}"
        # Wrong credentials leave the reserved failure in place as their record.
        await self._reserve_attempt(account_key, tenant)
        user = await self._verify_credentials(username, password, tenant_name, tenant)
        if (
            user.totp_enabled or _requires_totp(tenant)
        ) and not self._device_remembered(user, device_cookie):
            secret = None if user.totp_secret else totp.generate_secret()
            cookie = _seal(
                _CHALLENGE_PURPOSE,
                {"userId": user.id, "accountKey": account_key, "secret": secret},
            )
            if secret is None:
                return TotpChallenge(cookie=cookie)
            label = f"{user.username}@{tenant_name}" if tenant_name else user.username
            return TotpChallenge(
                cookie=cookie,
                secret=secret,
                otpauth_uri=totp.provisioning_uri(secret, label),
            )
        await self._login_failures.clear(account_key)
        return await self.start_session(user)

    async def complete_totp_login(
        self, cookie: str, code: str, *, remember_device: bool = False
    ) -> LoginResult:
        """Check the code for a challenged sign-in and start its session.

        On success a newly registered secret is stored (encrypted with the
        master key) and two-factor turned on; the accepted time step is
        recorded so the same code cannot be used again.

        Args:
            cookie: The challenge cookie set by the login response.
            code: The code the authenticator app shows.
            remember_device: Whether this browser may skip the code for the
                next :data:`DEVICE_TTL_SECONDS`.

        Returns:
            A :class:`LoginResult` for the new session, with a
            ``device_cookie`` if ``remember_device`` is set.

        Raises:
            UnauthorizedError: If the challenge is missing, expired, or
                unreadable, the account can no longer sign in, or its app was
                registered or reset since the challenge was issued.
            TooManyLoginAttemptsError: If the account is at its failure limit.
            InvalidTotpCodeError: If the code is wrong or already used.
        """
        cipher = get_secret_cipher()
        try:
            payload = _unseal(_CHALLENGE_PURPOSE, cookie, TOTP_CHALLENGE_TTL_SECONDS)
        except ValueError as exc:
            raise UnauthorizedError("The sign-in has expired") from exc
        user = await self._users.get(payload["userId"])
        tenant = await self._tenant_of(user) if user else None
        if user is None or not _can_sign_in(
            user, tenant is not None and tenant.enabled
        ):
            raise UnauthorizedError()
        enroll_secret: str | None = payload["secret"]
        if (enroll_secret is None) == (user.totp_secret is None):
            # Since the password was accepted, an admin reset the app, or another
            # sign-in registered one, which this challenge must not replace.
            raise UnauthorizedError("The sign-in has expired")
        account_key: str = payload["accountKey"]
        await self._reserve_attempt(account_key, tenant)
        secret = enroll_secret or cipher.decrypt(user.totp_secret or "")
        step = totp.verify(secret, code, None if enroll_secret else user.totp_last_step)
        if step is None:
            # The reserved failure stays as the record of this one.
            raise InvalidTotpCodeError()
        await self._login_failures.clear(account_key)
        user = await self._users.record_totp(
            user.id,
            secret=cipher.encrypt(enroll_secret) if enroll_secret else None,
            last_step=step,
        )
        result = await self.start_session(user)
        if remember_device:
            result.device_cookie = _seal(
                _DEVICE_PURPOSE,
                {"userId": user.id, "credentials": _credentials_hash(user)},
            )
        return result

    def _device_remembered(self, user: User, cookie: str) -> bool:
        """Return whether ``cookie`` lets this user skip the TOTP code.

        Call only once the password is verified. A missing, unreadable, or
        expired cookie, one of another user, or one issued before the password
        or the authenticator app changed is simply not accepted.

        Args:
            user: The user whose password was just accepted.
            cookie: The submitted remembered-device cookie, or empty.
        """
        try:
            payload = _unseal(_DEVICE_PURPOSE, cookie, DEVICE_TTL_SECONDS)
        except ValueError:
            return False
        return bool(
            payload["userId"] == user.id
            and payload["credentials"] == _credentials_hash(user)
        )

    async def totp_required(self, user: User) -> bool:
        """Return whether the user's tenant makes two-factor sign-in mandatory.

        Args:
            user: The user to check; a platform-scoped one never is.
        """
        return _requires_totp(await self._tenant_of(user))

    async def user_pats_allowed(self, user: User) -> bool:
        """Return whether the user's tenant lets members issue themselves tokens.

        Args:
            user: The user to check; a platform-scoped one never may.
        """
        tenant = await self._tenant_of(user)
        return tenant is not None and tenant.allow_user_pats

    async def _tenant_of(self, user: User) -> Tenant | None:
        """Return the user's tenant, or ``None`` for a platform-scoped user."""
        return await self._tenants.get(user.tenant_id) if user.tenant_id else None

    async def set_totp(self, user: User, password: str, enabled: bool) -> User:
        """Turn the signed-in user's own two-factor sign-in on or off.

        The password is checked against the sign-in failure count, like
        :meth:`change_password`. Turning it on registers no app yet: the user
        does that at their next sign-in. Turning it off forgets the app.

        Args:
            user: The signed-in user.
            password: Their current password.
            enabled: The new setting.

        Returns:
            The updated user.

        Raises:
            ForbiddenError: If the user has no password (an SSO-only account),
                or turns it off while their tenant requires it.
            TooManyLoginAttemptsError: If the account is at its failure limit.
            InvalidCurrentPasswordError: If ``password`` is wrong.
        """
        tenant = await self._check_current_password(user, password)
        if not enabled and _requires_totp(tenant):
            raise ForbiddenError("Your tenant requires two-factor authentication")
        if user.totp_enabled == enabled:
            return user
        return await self._users.update(
            user.id, UserUpdate(totp_enabled=enabled), user_id=user.id
        )

    async def _check_current_password(self, user: User, password: str) -> Tenant | None:
        """Check a signed-in user's password against the sign-in failure count.

        Args:
            user: The signed-in user.
            password: The submitted current password.

        Returns:
            The user's tenant, or ``None`` for a platform-scoped user.

        Raises:
            ForbiddenError: If the user has no password (an SSO-only account).
            TooManyLoginAttemptsError: If the account is at its failure limit.
            InvalidCurrentPasswordError: If ``password`` is wrong.
        """
        if user.password is None:
            raise ForbiddenError("This account signs in through SSO only")
        tenant = await self._tenant_of(user)
        # The key sign-in uses for this account, so both count the same failures.
        account_key = f"{tenant.name if tenant else ''}/{user.username}"
        await self._reserve_attempt(account_key, tenant)
        if not await asyncio.to_thread(verify_password, password, user.password):
            # The reserved failure stays as the record of this one.
            raise InvalidCurrentPasswordError()
        await self._login_failures.clear(account_key)
        return tenant

    async def change_password(
        self,
        user: User,
        session_token: str,
        current_password: str,
        new_password: str,
    ) -> User:
        """Replace a user's own password, keeping only the calling session.

        The current password is checked against the same failure count as
        sign-in, so a hijacked session cannot be used to guess it any faster
        than the sign-in form could. On success the must-change-password flag
        is cleared and every other session of the user is revoked.

        Args:
            user: The signed-in user changing their password.
            session_token: The raw token of the calling session, the one
                session left signed in.
            current_password: The submitted current password.
            new_password: The new plaintext password, already length-checked.

        Returns:
            The updated user.

        Raises:
            ForbiddenError: If the user has no password (an SSO-only account).
            TooManyLoginAttemptsError: If the account is at its failure limit.
            InvalidCurrentPasswordError: If ``current_password`` is wrong.
            PasswordUnchangedError: If ``new_password`` equals the current one.
        """
        await self._check_current_password(user, current_password)
        if new_password == current_password:
            raise PasswordUnchangedError()
        hashed = await asyncio.to_thread(hash_password, new_password)
        await self._sessions.delete_for_user(
            user.id, keep_token_hash=hash_token(session_token)
        )
        return await self._users.update(
            user.id,
            UserUpdate(password=hashed),
            user_id=user.id,
            must_change_password=False,
        )

    async def _reserve_attempt(self, account_key: str, tenant: Tenant | None) -> None:
        """Count this attempt as a failure, refusing it past the tenant's limit.

        The failure is committed first and the window counted after, so the
        count always includes this attempt and every one committed before it.
        Of any number of simultaneous attempts, the one counting last sees all
        the others that went on to a password check, so no more than the limit
        ever get one. An attempt over the limit deletes its own row again: a
        refusal checks no password, so it is not a failure and does not extend
        the lockout. Otherwise the row stays -- it *is* the failure, unless a
        successful check then clears the account. An attempt that ends in an
        unexpected error keeps its row too, erring toward the lock.

        Args:
            account_key: ``"<tenant name>/<username>"``, the throttled account.
            tenant: The account's tenant, or ``None`` for a platform-scoped
                account or an unknown tenant.

        Raises:
            TooManyLoginAttemptsError: If the account was already at the limit
                within the lockout window.
        """
        now = datetime.now(UTC)
        failure_id = await self._login_failures.record(
            account_key, now, now - timedelta(minutes=MAX_LOGIN_LOCKOUT_MINUTES)
        )
        # An unknown tenant gets the defaults, exactly like a known one that
        # never changed them, so the limit reveals nothing about existence.
        window = timedelta(
            minutes=tenant.login_lockout_minutes
            if tenant is not None
            else DEFAULT_LOGIN_LOCKOUT_MINUTES
        )
        limit = (
            tenant.login_max_failures
            if tenant is not None
            else DEFAULT_LOGIN_MAX_FAILURES
        )
        # The count includes this attempt's own row, hence ``>`` rather than ``>=``.
        count, oldest = await self._login_failures.recent(account_key, now - window)
        if count > limit and oldest is not None:
            await self._login_failures.discard(failure_id)
            if oldest.tzinfo is None:
                oldest = oldest.replace(tzinfo=UTC)
            retry_after = (oldest + window - now).total_seconds()
            raise TooManyLoginAttemptsError(int(retry_after) + 1)

    async def start_session(self, user: User) -> LoginResult:
        """Mint a login session for a user who has already been authenticated.

        Shared by password login and OIDC single sign-on, so both hand out
        identical sessions. Also deletes sessions already past the idle window.

        Args:
            user: The user to sign in; the caller has checked they may.

        Returns:
            A :class:`LoginResult` carrying the user and the freshly minted
            session and CSRF tokens.
        """
        session_token = generate_token()
        csrf_token = generate_token()
        await self._sessions.create(
            user_id=user.id,
            token_hash=hash_token(session_token),
            csrf_token=csrf_token,
            prune_before=datetime.now(UTC) - self._idle_timeout(),
        )
        return LoginResult(
            user=user, session_token=session_token, csrf_token=csrf_token
        )

    async def _verify_credentials(
        self,
        username: str,
        password: str,
        tenant_name: str | None,
        tenant: Tenant | None,
    ) -> User:
        """Return the user the credentials identify, if they may log in.

        Args:
            username: The submitted username.
            password: The submitted plaintext password.
            tenant_name: The submitted tenant name, if any.
            tenant: The tenant ``tenant_name`` resolved to, or ``None``.

        Returns:
            The enabled, non-deleted user whose password matches.

        Raises:
            UnauthorizedError: For every reason the login is refused.
        """
        tenant_id: str | None = None
        if tenant_name:
            if tenant is None or not tenant.enabled:
                await asyncio.to_thread(burn_password_check, password)
                raise UnauthorizedError("Invalid username or password")
            tenant_id = tenant.id
        user = await self._users.get_by_username(username, tenant_id=tenant_id)
        if user is None or not user.enabled or user.deleted_at is not None:
            # Pay the same bcrypt cost as a wrong password, so timing does
            # not reveal which accounts exist.
            await asyncio.to_thread(burn_password_check, password)
            raise UnauthorizedError("Invalid username or password")
        if user.password is None or user.service_account:
            # An SSO-only account or a service account has no hash to check;
            # pay the bcrypt cost anyway so its existence is not revealed by
            # timing.
            await asyncio.to_thread(burn_password_check, password)
            raise UnauthorizedError("Invalid username or password")
        if not await asyncio.to_thread(verify_password, password, user.password):
            raise UnauthorizedError("Invalid username or password")
        return user

    async def authenticate(self, session_token: str) -> User:
        """Resolve the user for a session token, sliding the idle timeout.

        The session, its user, and the user's tenant flag come from one query,
        and the session's last-active time is written only once it is older
        than :data:`TOUCH_INTERVAL` (or half the idle timeout, if shorter), so
        a typical request costs a single SELECT.

        Args:
            session_token: The raw token from the session cookie.

        Returns:
            The authenticated, still-enabled user, whose tenant (if any) is
            still enabled.

        Raises:
            UnauthorizedError: If the session is missing, expired, the
                backing user is gone or disabled, or a tenant-scoped user's
                tenant has been disabled. Expired and rejected sessions are
                deleted.
        """
        if not session_token:
            raise UnauthorizedError()
        token_hash = hash_token(session_token)
        found = await self._sessions.get_with_user(token_hash)
        if found is None:
            raise UnauthorizedError()
        session, user, tenant_enabled = found

        now = datetime.now(UTC)
        last_active = session.last_active_at
        if last_active.tzinfo is None:
            last_active = last_active.replace(tzinfo=UTC)
        if now - last_active > self._idle_timeout():
            await self._sessions.delete_by_token_hash(token_hash)
            raise UnauthorizedError("Session expired")

        if not _can_sign_in(user, bool(tenant_enabled)):
            await self._sessions.delete_by_token_hash(token_hash)
            raise UnauthorizedError()

        if now - last_active > min(TOUCH_INTERVAL, self._idle_timeout() / 2):
            await self._sessions.touch(session, now)
        return user

    async def get_csrf_token(self, session_token: str) -> str | None:
        """Return the CSRF token bound to a session token, if the session exists.

        Args:
            session_token: The raw token from the session cookie.

        Returns:
            The session's CSRF token, or ``None`` if no session matches.
        """
        if not session_token:
            return None
        session = await self._sessions.get_by_token_hash(hash_token(session_token))
        return session.csrf_token if session is not None else None

    async def logout(self, session_token: str) -> None:
        """Revoke the session identified by the given token, if any.

        Args:
            session_token: The raw token from the session cookie.
        """
        if session_token:
            await self._sessions.delete_by_token_hash(hash_token(session_token))


def _seal(purpose: str, claims: dict[str, Any]) -> str:
    """Encrypt a cookie's claims under the master key, for :func:`_unseal`.

    Args:
        purpose: What the cookie is for, so that none passes for another.
        claims: The JSON-serializable content.
    """
    return get_secret_cipher().encrypt(json.dumps({**claims, "purpose": purpose}))


def _unseal(purpose: str, cookie: str, ttl: int) -> dict[str, Any]:
    """Return the claims of a cookie made by :func:`_seal`.

    Args:
        purpose: The purpose the cookie must have been sealed for.
        cookie: The submitted cookie, or empty.
        ttl: Its maximum age in seconds.

    Raises:
        ValueError: If the cookie is missing, unreadable, expired, or sealed
            for another purpose.
    """
    claims: dict[str, Any] = json.loads(get_secret_cipher().decrypt(cookie, ttl=ttl))
    if claims.get("purpose") != purpose:
        raise ValueError("The cookie was issued for another purpose")
    return claims


def _credentials_hash(user: User) -> str:
    """Return a hash that changes with the user's password or authenticator app.

    It covers the stored forms, so rotating the master key (which re-encrypts
    the TOTP secret) changes it too.
    """
    return hash_token(f"{user.password}\n{user.totp_secret}")


def _requires_totp(tenant: Tenant | None) -> bool:
    """Return whether a tenant makes two-factor sign-in mandatory."""
    return tenant is not None and tenant.require_totp


def account_active(user: User, tenant_enabled: bool) -> bool:
    """Return whether an account may act at all: enabled, not deleted, tenant enabled.

    Shared by session sign-in (:func:`_can_sign_in`) and personal access
    tokens (:mod:`services.personal_access_token`), so disabling or deleting a
    user, or disabling their tenant, cuts off both at once.

    Args:
        user: The account.
        tenant_enabled: Whether its tenant is enabled; ignored for a
            platform-scoped account.
    """
    return (
        user.enabled
        and user.deleted_at is None
        and (user.tenant_id is None or tenant_enabled)
    )


def _can_sign_in(user: User, tenant_enabled: bool) -> bool:
    """Return whether an account may hold a session.

    A service account never may: it acts only through personal access tokens.

    Args:
        user: The account.
        tenant_enabled: Whether its tenant is enabled; ignored for a
            platform-scoped account.
    """
    return not user.service_account and account_active(user, tenant_enabled)
