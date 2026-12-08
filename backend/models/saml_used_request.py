"""Answered SAML AuthnRequest model, the store that stops a response being replayed.

A bearer assertion is good until its ``NotOnOrAfter``, so a captured
``SAMLResponse`` (with the browser's state cookie) could otherwise be posted to
the ACS again and mint another session. Each :class:`SamlUsedRequest` row marks
one AuthnRequest ``ID`` as answered, so every backend replica refuses a second
response to it. Rows outlive the state cookie that names the request and are
pruned whenever a new one is recorded.

Like :class:`~models.login_failure.LoginFailure`, this model does **not**
inherit :class:`~models.base.BaseEntity`: the row exists before any user is known.
"""

from datetime import datetime

from sqlmodel import Field, SQLModel

from models.base import TZDateTime


class SamlUsedRequest(SQLModel, table=True):
    """One AuthnRequest a SAML response has already answered."""

    __tablename__ = "saml_used_requests"

    request_id: str = Field(primary_key=True)
    expires_at: datetime = Field(sa_type=TZDateTime)
