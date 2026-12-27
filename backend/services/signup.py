"""Self-service sign-up: a visitor creates a tenant of their own and becomes its admin.

Sign-up takes two steps, so an account is only ever made for an address its
owner controls:

1. :meth:`SignupService.request` stores the submitted form as a
   :class:`~models.pending_signup.PendingSignup` and mails a confirmation link
   to the address. Nothing else is created.
2. :meth:`SignupService.complete`, reached from the page that link opens,
   turns the pending row into a tenant and its admin user, deletes the row,
   and signs the admin in.

Sign-up is offered only while ``config.Settings.signup_enabled``
(``SIGNUP_ENABLED``) is set, ``APP_BASE_URL`` is set (the link is built from
it), and email delivery is configured in System Settings. The link carries the
token in its fragment (``/signup/verify#<token>``), which browsers never send
to a server, so it stays out of access logs and ``Referer`` headers.

The mail goes out directly through the SMTP relay, not through the outbound
email queue: queued messages belong to a tenant, and there is none yet. The
endpoint is unauthenticated, so one address gets at most one confirmation per
:data:`RESEND_INTERVAL`, which keeps the form from being used to flood someone
else's inbox.

The tenant's name -- also its subdomain -- is derived from the chosen username
plus a random suffix, so the visitor never has to pick a globally unique one.
The tenant and its admin user are written in one transaction rather than
through ``SqlTenantRepository``/``SqlUserRepository``, which each commit on
their own: a failure between the two would otherwise leave a tenant nobody can
sign in to. Both rows are stamped with the system user as creator, like the
tenant and admin seeded at startup (``infrastructure/bootstrap.py``).
"""

import asyncio
import re
import secrets
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, EmailStr, Field
from pydantic.alias_generators import to_camel
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure.auth_tokens import generate_token, hash_token
from infrastructure.captcha import CaptchaVerifier
from infrastructure.email_sender import SmtpConfig, SmtpEmailSender
from infrastructure.password import hash_password
from models.agent_skill import builtin_skill_row
from models.constraints import Password, PersonName, Username
from models.mcp_server import builtin_server_row
from models.pending_signup import PendingSignup
from models.tenant import Tenant
from models.user import SYSTEM_USER_ID, Role, User
from repositories.exceptions import (
    CaptchaFailedError,
    ForbiddenError,
    InvalidSignupLinkError,
    TenantLimitReachedError,
    TooManySignupRequestsError,
)
from repositories.tenant import SqlTenantRepository
from services.auth import AuthService, LoginResult
from services.system_settings import SystemSettingsService

#: How long a confirmation link stays usable.
CONFIRMATION_TTL = timedelta(hours=24)
#: The least time between two confirmation emails to the same address.
RESEND_INTERVAL = timedelta(minutes=1)
#: Tenant names tried before giving up; a collision needs the same username
#: base and the same 24-bit random suffix, so a second try practically never
#: happens.
_NAME_ATTEMPTS = 3

_SUBJECT = "Confirm your A2Flow sign-up"
_BODY = """\
Someone, hopefully you, asked to create an A2Flow account with this address.

To finish signing up, open this link within 24 hours and choose
"Complete sign-up":

{link}

If you did not ask for this, ignore this email. Nothing is created until the
link is used.
"""


class SignupRequest(BaseModel):
    """What a visitor enters on the sign-up page."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    email: EmailStr
    username: Username
    first_name: PersonName
    last_name: PersonName
    password: Password
    captcha_token: str | None = Field(default=None, max_length=16384)


class SignupCompletion(BaseModel):
    """The token from a sign-up confirmation link."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    token: str


def tenant_name_for(username: str) -> str:
    """Derive a fresh tenant name (a ``TenantSlug``) from a username.

    The username is lowercased and every run of characters outside
    ``[a-z0-9]`` becomes one hyphen, then a random six-hex-digit suffix is
    appended, e.g. ``John.Doe`` → ``john-doe-3fa9c1``.

    Args:
        username: The username the visitor chose.

    Returns:
        A kebab-case name of at most 57 characters.
    """
    base = re.sub(r"[^a-z0-9]+", "-", username.lower()).strip("-")[:50].strip("-")
    return f"{base or 'tenant'}-{secrets.token_hex(3)}"


class SignupService:
    """Mails sign-up confirmations and turns confirmed ones into a tenant and its admin."""

    def __init__(
        self,
        session: AsyncSession,
        auth: AuthService,
        system_settings: SystemSettingsService,
        sender: SmtpEmailSender,
        captcha_verifier: CaptchaVerifier,
    ) -> None:
        """Initialize the service.

        Args:
            session: The request's database session, written to directly so
                each step commits as one transaction.
            auth: Mints the new admin's login session.
            system_settings: Resolves the SMTP relay and CAPTCHA configuration.
            sender: Sends the confirmation email.
            captcha_verifier: Verifies visitor CAPTCHA tokens when enabled.
        """
        self._session = session
        self._auth = auth
        self._system_settings = system_settings
        self._sender = sender
        self._captcha = captcha_verifier

    async def _smtp(self) -> SmtpConfig | None:
        """Return the relay to mail confirmations through, or ``None`` if sign-up is off.

        ``None`` while ``SIGNUP_ENABLED`` or ``APP_BASE_URL`` is unset, or email
        delivery is not configured.
        """
        settings = get_settings()
        if not settings.signup_enabled or settings.app_base_url is None:
            return None
        return await self._system_settings.resolve_smtp()

    async def available(self) -> bool:
        """Return whether visitors can sign up on this deployment.

        ``False`` while sign-up is off or not configured, and once the tenant
        limit (``system_settings.max_tenants``) is reached.
        """
        return (
            await self._smtp() is not None
            and not await SqlTenantRepository(self._session).at_capacity()
        )

    async def request(
        self,
        data: SignupRequest,
        *,
        remote_ip: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Store a sign-up form and mail its confirmation link.

        Args:
            data: The visitor's sign-up form.
            remote_ip: Optional client IP address forwarded to the CAPTCHA
                verifier when globally routable.
            user_agent: Optional ``User-Agent`` header forwarded to the
                CAPTCHA verifier.

        Raises:
            ForbiddenError: If sign-up is not available (see :meth:`available`).
            TenantLimitReachedError: If the tenant limit is already reached, so
                a link mailed now could not be used.
            CaptchaFailedError: If CAPTCHA is enabled and the token is missing,
                blank, or rejected by the provider.
            CaptchaUnavailableError: If CAPTCHA is enabled and the provider or
                stored CAPTCHA secret cannot be used.
            TooManySignupRequestsError: If a confirmation went to this address
                within :data:`RESEND_INTERVAL`.
            EmailSendError: If the relay rejected the message or could not be
                reached; nothing is stored then.
        """
        config = await self._smtp()
        if config is None:
            raise ForbiddenError("Sign-up is disabled")
        if await SqlTenantRepository(self._session).at_capacity():
            raise TenantLimitReachedError()
        captcha = await self._system_settings.resolve_captcha()
        if captcha is not None:
            if not data.captcha_token or not data.captcha_token.strip():
                raise CaptchaFailedError()
            await self._captcha.verify(
                captcha,
                data.captcha_token,
                remote_ip=remote_ip,
                user_agent=user_agent,
            )
        now = datetime.now(UTC)
        # ponytail: check-then-insert, so two requests racing within a few
        # milliseconds can both pass; the throttle is against flooding, not exact.
        recent = select(PendingSignup.id).where(
            col(PendingSignup.email) == data.email,
            col(PendingSignup.created_at) > now - RESEND_INTERVAL,
        )
        if (await self._session.exec(recent.limit(1))).first() is not None:
            raise TooManySignupRequestsError()
        await self._session.exec(
            delete(PendingSignup).where(col(PendingSignup.expires_at) <= now)
        )
        token = generate_token()
        self._session.add(
            PendingSignup(
                email=data.email,
                username=data.username,
                first_name=data.first_name,
                last_name=data.last_name,
                password=await asyncio.to_thread(hash_password, data.password),
                token_hash=hash_token(token),
                created_at=now,
                expires_at=now + CONFIRMATION_TTL,
            )
        )
        link = f"{get_settings().app_base_url}/signup/verify#{token}"
        await self._sender.send(
            config, to=data.email, subject=_SUBJECT, body=_BODY.format(link=link)
        )
        # Committed only once the mail is out: a failed send leaves no row
        # behind to block a retry through the throttle.
        await self._session.commit()

    async def complete(self, token: str) -> tuple[LoginResult, Tenant]:
        """Create the tenant (with its built-in rows) and admin, then sign in.

        Args:
            token: The token from the confirmation link.

        Returns:
            The new admin's login result and the new tenant.

        Raises:
            ForbiddenError: If ``SIGNUP_ENABLED`` has been turned off since.
            TenantLimitReachedError: If the tenant limit was reached since the
                link was mailed. The pending sign-up is kept, so the link works
                again if the limit is raised before it expires.
            InvalidSignupLinkError: If the token is unknown, already used, or
                expired.
            IntegrityError: If every generated tenant name was taken.
        """
        if not get_settings().signup_enabled:
            raise ForbiddenError("Sign-up is disabled")
        # ponytail: count-then-insert, so completions racing within a few
        # milliseconds can overshoot the limit by one; take a lock if that matters.
        tenants = SqlTenantRepository(self._session)
        if await tenants.at_capacity():
            raise TenantLimitReachedError()
        llm_mode = await tenants.default_llm_mode()
        stmt = select(PendingSignup).where(
            col(PendingSignup.token_hash) == hash_token(token),
            col(PendingSignup.expires_at) > datetime.now(UTC),
        )
        pending = (await self._session.exec(stmt)).first()
        if pending is None:
            raise InvalidSignupLinkError()
        # Copied out up front: a rollback below expires the loaded row.
        pending_id, username = pending.id, pending.username
        first_name, last_name = pending.first_name, pending.last_name
        password, email = pending.password, pending.email
        for attempt in range(_NAME_ATTEMPTS):
            name = tenant_name_for(username)
            tenant = Tenant(
                display_name=name,
                name=name,
                enabled=True,
                llm_mode=llm_mode,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
            user = User(
                username=username,
                first_name=first_name,
                last_name=last_name,
                password=password,
                email=email,
                enabled=True,
                email_verified=True,
                roles=[Role.admin.value],
                tenant_id=tenant.id,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
            try:
                self._session.add(tenant)
                # Flushed first so the tenants row exists when the users row's
                # foreign key to it is checked.
                await self._session.flush()
                self._session.add(user)
                self._session.add(builtin_server_row(tenant.id, SYSTEM_USER_ID))
                self._session.add(builtin_skill_row(tenant.id, SYSTEM_USER_ID))
                await self._session.exec(
                    delete(PendingSignup).where(col(PendingSignup.id) == pending_id)
                )
                await self._session.commit()
            except IntegrityError:
                # The only unique values here are the tenant's name and
                # display name: the user is the first one in a new tenant.
                await self._session.rollback()
                if attempt == _NAME_ATTEMPTS - 1:
                    raise
                continue
            return await self._auth.start_session(user), tenant
        raise AssertionError("unreachable")
