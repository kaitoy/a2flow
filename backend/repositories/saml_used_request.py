"""SamlUsedRequest repository: Protocol interface and SQLModel-backed implementation."""

from datetime import datetime
from typing import Protocol

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, delete
from sqlmodel.ext.asyncio.session import AsyncSession

from models.saml_used_request import SamlUsedRequest
from repositories._integrity import is_unique_error


class SamlUsedRequestRepository(Protocol):
    """Interface for marking SAML AuthnRequests answered, once each."""

    async def consume(
        self, request_id: str, *, expires_at: datetime, now: datetime
    ) -> bool: ...


class SqlSamlUsedRequestRepository:
    """SQLModel-backed implementation of :class:`SamlUsedRequestRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the repository.

        Args:
            session: The request-scoped async database session.
        """
        self._db = session

    async def consume(
        self, request_id: str, *, expires_at: datetime, now: datetime
    ) -> bool:
        """Mark ``request_id`` answered, unless it already was; prune expired rows.

        The row is committed before this returns, and the primary key decides a
        race, so of two responses to one request across replicas only one wins.

        Args:
            request_id: The AuthnRequest ``ID`` the response answers.
            expires_at: When the mark may be forgotten: past the life of the
                state cookie that names the request.
            now: The current time; rows expired by then are deleted.

        Returns:
            ``True`` the first time, ``False`` if the request was answered before.
        """
        await self._db.exec(
            delete(SamlUsedRequest).where(col(SamlUsedRequest.expires_at) < now)
        )
        self._db.add(SamlUsedRequest(request_id=request_id, expires_at=expires_at))
        try:
            await self._db.commit()
        except IntegrityError as exc:
            await self._db.rollback()
            if not is_unique_error(exc):
                raise
            return False
        return True
