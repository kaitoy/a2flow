"""Personal access token (PAT) models.

A personal access token lets an API client act as one user without a browser
session: the client sends the raw token in the ``X-A2FLOW-ACCESS-TOKEN`` header
(see :mod:`dependencies.auth`). Only the SHA-256 hash of the token is stored, like
a session token (:mod:`infrastructure.auth_tokens`); the raw value is returned
once, in the response that creates it, and never again.

What a token may do is the intersection of three things:

* the **effective roles** of the user who owns it -- a token never exceeds them;
* its **scopes** -- for each API resource (the first path segment after
  ``/api/v1``), ``read`` (safe methods) or ``write`` (everything, reads
  included); a resource it does not name is refused;
* the owner's **access-control tags**, which hide tagged records exactly as
  they do in the GUI.

The first and last need no code of their own: a token resolves to its owner's
``User``, from which every role check and repository filter already derives.
The scope check is :func:`dependencies.auth.get_session_user`.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import field_serializer, field_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import Column, ForeignKeyConstraint, Index, UniqueConstraint
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from models.base import BaseEntity, JSONColumn, TZDateTime, iso_z_or_none
from models.constraints import EntityName
from models.tenant_scoped import TenantScoped

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)

#: Prefix of every raw token, so one is recognizable in a log or a leak scan.
PAT_PREFIX = "a2fpat_"
#: How many leading characters of the raw token are kept to tell tokens apart.
PAT_DISPLAY_LENGTH = len(PAT_PREFIX) + 4


class PatResource(StrEnum):
    """API resources a token can be granted, named by their path segment.

    Left out on purpose: ``auth`` and ``health`` (not token-authenticated),
    ``personal-access-tokens`` (a token never manages tokens, so it cannot
    mint itself a wider one), and the routers only a ``super_admin`` can use
    (``agent``, ``sessions``, ``system-settings``, ``tenants``) -- a token's
    owner is always tenant-scoped, so they could never pass anyway.
    """

    admin_settings = "admin-settings"
    agent_skills = "agent-skills"
    approvals = "approvals"
    data_records = "data-records"
    data_schemas = "data-schemas"
    demo_data = "demo-data"
    impersonation_events = "impersonation-events"
    knowledge_bases = "knowledge-bases"
    mcp_registry = "mcp-registry"
    mcp_servers = "mcp-servers"
    mcp_tool_certificates = "mcp-tool-certificates"
    mcp_tool_invocations = "mcp-tool-invocations"
    mcp_tool_mocks = "mcp-tool-mocks"
    metrics = "metrics"
    notifications = "notifications"
    outbound_emails = "outbound-emails"
    secrets = "secrets"
    tags = "tags"
    user_groups = "user-groups"
    users = "users"
    workflow_executions = "workflow-executions"
    workflow_task_templates = "workflow-task-templates"
    workflow_tasks = "workflow-tasks"
    workflows = "workflows"


class PatAccess(StrEnum):
    """What a token may do with a resource. ``write`` includes ``read``."""

    read = "read"
    write = "write"


def scope_allows(scopes: Mapping[str, str], resource: str, *, write: bool) -> bool:
    """Return whether ``scopes`` grants a read or write of ``resource``.

    Args:
        scopes: The token's resource-to-access map.
        resource: The first path segment of the request after ``/api/v1``.
        write: Whether the request is a write (any unsafe HTTP method).

    Returns:
        ``True`` if the resource is granted ``write``, or ``read`` for a read.
    """
    granted = scopes.get(resource)
    return granted == PatAccess.write or (granted == PatAccess.read and not write)


class PersonalAccessTokenBase(SQLModel):
    """The fields a token is issued with, shared by the request, table and read view.

    Carries no validators: the read view must load a token that has since
    expired, which :class:`PersonalAccessTokenCreate` would refuse.
    ``expires_at`` of ``None`` means the token never expires.
    """

    model_config = _alias_config
    #: The user the token acts as.
    user_id: str
    name: EntityName
    #: Access per resource; a resource left out is not granted.
    scopes: dict[PatResource, PatAccess] = Field(
        default_factory=dict, sa_column=Column(JSONColumn, nullable=False)
    )
    expires_at: datetime | None = Field(default=None, sa_type=TZDateTime)


class PersonalAccessTokenCreate(PersonalAccessTokenBase):
    """Request body for issuing a token: the shared fields, checked."""

    @field_validator("scopes")
    @classmethod
    def _require_scope(
        cls, scopes: dict[PatResource, PatAccess]
    ) -> dict[PatResource, PatAccess]:
        """Refuse a token that grants nothing, since it could never be used."""
        if not scopes:
            raise ValueError("Grant the token at least one resource")
        return scopes

    @field_validator("expires_at")
    @classmethod
    def _require_future_expiry(cls, value: datetime | None) -> datetime | None:
        """Refuse an expiry already past; a naive value is read as UTC."""
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        if value <= datetime.now(UTC):
            raise ValueError("The expiry must be in the future")
        return value


class PersonalAccessToken(
    PersonalAccessTokenCreate, TenantScoped, BaseEntity, table=True
):
    """A stored token: its hash, never the token itself.

    ``user_id`` cascades: hard-deleting the owner removes their tokens. A
    soft-deleted owner's tokens are deleted by
    :meth:`repositories.user.SqlUserRepository.delete`.
    """

    __tablename__ = "personal_access_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_personal_access_tokens_token_hash"),
        Index("ix_personal_access_tokens_user_id", "user_id"),
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_personal_access_tokens_user_id",
        ),
    )

    #: SHA-256 of the raw token (:func:`infrastructure.auth_tokens.hash_token`).
    token_hash: str
    #: The first :data:`PAT_DISPLAY_LENGTH` characters of the raw token.
    token_prefix: str
    last_used_at: datetime | None = Field(default=None, sa_type=TZDateTime)


class PersonalAccessTokenRead(PersonalAccessTokenBase, BaseEntity):
    """Read view of a token: everything but its hash."""

    model_config = _alias_config
    tenant_id: str
    token_prefix: str
    last_used_at: datetime | None = None

    @field_serializer("expires_at", "last_used_at", when_used="json")
    def _serialize_optional_datetime(self, dt: datetime | None) -> str | None:
        """Serialize the timestamp as ISO-8601 with a ``Z`` suffix, or ``None``."""
        return iso_z_or_none(dt)


class PersonalAccessTokenCreated(PersonalAccessTokenRead):
    """Response to issuing a token: the read view plus the raw token, shown once."""

    token: str
