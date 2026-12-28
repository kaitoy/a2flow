"""Builders for services that tests drive without going through the API."""

from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.secret_cipher import get_secret_cipher
from repositories.auth_session import SqlAuthSessionRepository
from repositories.effective_roles import SqlEffectiveRoleRepository
from repositories.system_settings import SqlSystemSettingsRepository
from repositories.user import SqlUserRepository
from services.email_verification import EmailVerificationService
from services.system_settings import SystemSettingsService
from services.user import UserService


def make_user_service(session: AsyncSession) -> UserService:
    """Build a UserService whose collaborators all share one session."""
    users = SqlUserRepository(session)
    settings = SystemSettingsService(
        SqlSystemSettingsRepository(session), get_secret_cipher()
    )
    return UserService(
        users,
        SqlEffectiveRoleRepository(session),
        SqlAuthSessionRepository(session),
        EmailVerificationService(session, users, settings),
    )
