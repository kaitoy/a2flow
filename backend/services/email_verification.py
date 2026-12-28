"""Verifying that a user reads mail at the address an admin registered for them.

:meth:`EmailVerificationService.notify` queues a message with a link, and
:meth:`EmailVerificationService.confirm`, reached from the page the link opens,
sets ``users.email_verified``.

Nothing is stored for a link. Its token holds the user's id and address,
encrypted under the master key (:func:`infrastructure.secret_cipher.seal`), and
counts only while the user still has that address. It rides in the fragment
(``/verify-email#<token>``), which browsers never send to a server, so it stays
out of access logs and ``Referer`` headers.

The message goes on the outbound email queue under the *user's* tenant, not the
acting one, so a super admin who has selected no tenant can still create users.
Admins can read queued messages, link included; that gives them nothing, since
an admin may set ``email_verified`` directly.
"""

from datetime import timedelta

from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure.secret_cipher import seal, unseal
from models.outbound_email import OutboundEmailCreate
from models.user import User
from repositories.exceptions import (
    InvalidEmailVerificationLinkError,
    UserValidationError,
)
from repositories.outbound_email import SqlOutboundEmailRepository
from repositories.user import UserRepository
from services.system_settings import SystemSettingsService

#: How long a verification link stays usable.
LINK_TTL = timedelta(hours=24)

#: Purpose the tokens are sealed for.
_PURPOSE = "email-verification"

_SUBJECT = "Verify your email address for A2Flow"
_BODY = """\
An A2Flow admin registered this address for the account "{username}".

To verify that the address is yours, open this link within 24 hours and choose
"Verify email address":

{link}

If you do not know about this account, ignore this email.
"""


class EmailVerificationService:
    """Queues verification links and redeems them."""

    def __init__(
        self,
        session: AsyncSession,
        users: UserRepository,
        system_settings: SystemSettingsService,
    ) -> None:
        """Initialize the service.

        Args:
            session: The request's database session, which the message is
                queued through.
            users: Repository holding the verified flag.
            system_settings: Says whether email delivery is configured.
        """
        self._session = session
        self._users = users
        self._system_settings = system_settings

    async def notify(self, user: User, *, acting_user_id: str) -> bool:
        """Queue a verification link to the user's address, if one is called for.

        Args:
            user: The user to mail.
            acting_user_id: The admin behind it, recorded on the queued message.

        Returns:
            ``False``, with nothing queued, if the address is already verified,
            the user is a service account or belongs to no tenant (a queued
            message must), or ``APP_BASE_URL`` or email delivery is not
            configured.
        """
        base_url = get_settings().app_base_url
        if (
            user.email_verified
            or user.service_account
            or user.tenant_id is None
            or base_url is None
            or await self._system_settings.resolve_smtp() is None
        ):
            return False
        token = seal(_PURPOSE, {"user_id": user.id, "email": user.email})
        # Some mail clients leave trailing "=" out of the link they make, so the
        # padding is dropped here and restored in confirm().
        link = f"{base_url}/verify-email#{token.rstrip('=')}"
        SqlOutboundEmailRepository(self._session, tenant_id=user.tenant_id).stage(
            OutboundEmailCreate(
                to_email=user.email,
                subject=_SUBJECT,
                body=_BODY.format(username=user.username, link=link),
            ),
            user_id=acting_user_id,
        )
        await self._session.commit()
        return True

    async def resend(self, user: User, *, acting_user_id: str) -> None:
        """Queue a fresh link because an admin asked for one.

        Args:
            user: The user to mail.
            acting_user_id: The admin asking.

        Raises:
            UserValidationError: If :meth:`notify` has no reason or no way to
                mail this user.
        """
        if not await self.notify(user, acting_user_id=acting_user_id):
            raise UserValidationError(
                "No verification email can be sent: the address is already "
                "verified, the account is a service account or has no tenant, "
                "or email delivery is not configured"
            )

    async def confirm(self, token: str) -> None:
        """Mark the address a link was mailed to as verified.

        Args:
            token: The token from the link.

        Raises:
            InvalidEmailVerificationLinkError: If the token is malformed or
                expired, or the user is deleted or has another address now.
        """
        try:
            claims = unseal(
                _PURPOSE,
                token + "=" * (-len(token) % 4),
                int(LINK_TTL.total_seconds()),
            )
        except ValueError as exc:
            raise InvalidEmailVerificationLinkError() from exc
        if not await self._users.mark_email_verified(
            claims["user_id"], claims["email"]
        ):
            raise InvalidEmailVerificationLinkError()
