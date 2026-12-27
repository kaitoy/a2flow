"""LRU-cached singleton dependencies for ADK, skill, and secret services.

Provides process-wide singletons (ADK session service, agent registry, skill
manager, secret cipher) created lazily on first resolution and
cached for the lifetime of the process. Tests override the underlying factory
functions via ``app.dependency_overrides``.
"""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from google.adk.sessions import BaseSessionService
from google.adk.sessions.database_session_service import DatabaseSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService

from config import Settings
from config import get_settings as get_settings
from infrastructure.agent import AgentRegistry
from infrastructure.captcha import CaptchaVerifier
from infrastructure.captcha import get_captcha_verifier as get_captcha_verifier
from infrastructure.database import ASYNC_DB_URL, DB_URL, is_sqlite_url, pool_kwargs
from infrastructure.email_sender import SmtpEmailSender
from infrastructure.email_sender import get_email_sender as get_email_sender
from infrastructure.oidc_client import OidcClient
from infrastructure.oidc_client import get_oidc_client as get_oidc_client
from infrastructure.secret_cipher import SecretCipher
from infrastructure.secret_cipher import get_secret_cipher as get_secret_cipher
from infrastructure.skill_manager import SkillManager
from infrastructure.skill_manager import get_skill_manager as get_skill_manager

from .context import APP_NAME


@lru_cache(maxsize=1)
def get_session_service() -> BaseSessionService:
    """Return the LRU-cached ADK session service singleton.

    SQLite ``DB_URL``s keep the aiosqlite-based service; any other database
    (e.g. PostgreSQL) uses the SQLAlchemy-based service with the async-driver
    URL, so the ADK session store always lives in the same database as the
    REST API data. Its engine is a second connection pool, sized like the
    request engine's (:func:`infrastructure.database.pool_kwargs`).
    """
    if is_sqlite_url(DB_URL):
        return SqliteSessionService(DB_URL)
    return DatabaseSessionService(ASYNC_DB_URL, **pool_kwargs())


@lru_cache(maxsize=1)
def get_agent_registry() -> AgentRegistry:
    """Return the LRU-cached agent registry singleton."""
    return AgentRegistry(
        session_service=get_session_service(),
        app_name=APP_NAME,
    )


SessionServiceDep = Annotated[BaseSessionService, Depends(get_session_service)]
AgentRegistryDep = Annotated[AgentRegistry, Depends(get_agent_registry)]
SkillManagerDep = Annotated[SkillManager, Depends(get_skill_manager)]
SecretCipherDep = Annotated[SecretCipher, Depends(get_secret_cipher)]
EmailSenderDep = Annotated[SmtpEmailSender, Depends(get_email_sender)]
OidcClientDep = Annotated[OidcClient, Depends(get_oidc_client)]
CaptchaVerifierDep = Annotated[CaptchaVerifier, Depends(get_captcha_verifier)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
