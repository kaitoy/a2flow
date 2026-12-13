"""Tenant data models for create, update, and database persistence.

A Tenant is the top-level organizational boundary for multi-tenancy: every
tenant-scoped user (``User.tenant_id``) belongs to exactly one Tenant, and a
user's ``roles`` (see :class:`models.user.Role`) apply within that tenant
only — except ``super_admin``, which is platform-wide and ignores tenancy.

A tenant may also carry the connection to **its own** HashiCorp Vault, which its
``vault``-type secrets are read from (see :mod:`infrastructure.vault_client`).
The tenant's own ``admin`` sets it through :class:`AdminSettingsUpdate`.
``vault_addr`` is :data:`models.constraints.HttpUrl`, so a tenant user cannot
point A2Flow at a private address.

A tenant without its own Vault reads from the **global Vault** whose address is
in :class:`models.system_settings.SystemSettings`, logging in with a credential
of its own (:class:`TenantGlobalVaultFields`) that a ``super_admin`` registers.
What that credential may read is decided by the policies attached to it in
Vault, which is what keeps tenants apart there.

Both credentials -- the static token, or the AppRole secret id -- follow the
write-only pattern of :class:`models.system_settings.SystemSettings`: they are
stored as Fernet ciphertext (encrypted in :class:`services.tenant.TenantService`)
and never serialized; the read views replace them with ``*_credential_set``
flags.

Every tenant also carries ``data_key``, its own Fernet key wrapped with the
deployment's master key (see :mod:`infrastructure.secret_cipher`). The
credentials above, the tenant's local secrets and its MCP tool certificates'
private keys are all encrypted with it, never with the master key directly.
"""

from enum import StrEnum
from typing import Annotated

from pydantic.alias_generators import to_camel
from sqlalchemy import Index, UniqueConstraint
from sqlalchemy import false as sa_false
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from infrastructure.secret_cipher import new_data_key
from models.base import BaseEntity
from models.constraints import (
    EntityName,
    HttpUrl,
    SecretRef,
    ShortText,
    TenantSlug,
    VaultMount,
)

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)


#: AppRole login mount used when a tenant names none.
DEFAULT_VAULT_APPROLE_MOUNT = "approle"

#: Failed sign-ins an account may have before it is locked, unless its tenant
#: sets otherwise. Also the limit for platform-scoped accounts, which have no
#: tenant.
DEFAULT_LOGIN_MAX_FAILURES = 5
#: How long, in minutes, failures are counted and an account stays locked,
#: unless its tenant sets otherwise.
DEFAULT_LOGIN_LOCKOUT_MINUTES = 15
#: Upper bound of :attr:`TenantUpdate.login_lockout_minutes` (one day). Failure
#: rows older than this can never count again, so they are pruned.
MAX_LOGIN_LOCKOUT_MINUTES = 1440

#: A tenant's failed sign-in limit.
LoginMaxFailures = Annotated[int, Field(ge=1, le=100)]
#: A tenant's lockout duration in minutes.
LoginLockoutMinutes = Annotated[int, Field(ge=1, le=MAX_LOGIN_LOCKOUT_MINUTES)]


class VaultAuthMethod(StrEnum):
    """How A2Flow authenticates to a tenant's Vault."""

    #: A static token, sent as ``X-Vault-Token`` as is.
    token = "token"
    #: An AppRole login (role id + secret id) that mints short-lived tokens.
    approle = "approle"


class TenantVaultFields(SQLModel):
    """The tenant's own Vault connection, as its ``admin`` submits it.

    ``vault_credential`` is write-only and, like
    :attr:`models.system_settings.SystemSettingsUpdate.smtp_password`, an
    **empty string** means "keep the stored one" while an explicit ``null``
    clears it. The cross-field rules (an address needs an auth method and a
    credential, AppRole needs a role id) are checked against the merged result
    by :func:`services.vault_settings.prepare_vault_fields`.
    """

    model_config = _alias_config
    vault_addr: HttpUrl | None = None
    vault_auth_method: VaultAuthMethod | None = None
    vault_role_id: ShortText | None = None
    vault_approle_mount: VaultMount | None = None
    vault_credential: str | None = Field(default=None, max_length=4096)


class TenantGlobalVaultFields(SQLModel):
    """The tenant's credential for the global Vault, as a ``super_admin`` submits it.

    The address is the global one, so there is none here. ``global_vault_credential``
    has the same write-only semantics as ``vault_credential``, and the same
    cross-field rules apply (:func:`services.vault_settings.prepare_vault_fields`).
    """

    model_config = _alias_config
    global_vault_auth_method: VaultAuthMethod | None = None
    global_vault_role_id: ShortText | None = None
    global_vault_approle_mount: VaultMount | None = None
    global_vault_credential: str | None = Field(default=None, max_length=4096)


class SsoProtocol(StrEnum):
    """Which protocol a tenant's single sign-on speaks to its identity provider."""

    oidc = "oidc"
    saml = "saml"


class TenantSsoFields(SQLModel):
    """The tenant's single sign-on settings, as its ``admin`` submits them.

    A tenant signs in through one identity provider, over ``sso_protocol``:
    the ``oidc_*`` fields configure OpenID Connect, ``saml_idp_metadata`` (the
    IdP's metadata document, pasted as is) SAML 2.0. ``sso_groups_claim`` and
    ``sso_trust_email`` apply to either.

    ``oidc_client_secret`` is write-only: a non-empty value is stored as Fernet
    ciphertext, an **empty string** clears the stored secret, and omitting the
    field leaves it unchanged. The enable rule (with OIDC an issuer, a client id
    and a secret, with SAML usable metadata, must be present when
    ``sso_enabled`` is true) and the issuer's URL safety are checked against the
    merged result by :class:`services.tenant.TenantService`.
    """

    model_config = _alias_config
    sso_enabled: bool | None = None
    sso_protocol: SsoProtocol | None = None
    saml_idp_metadata: str | None = Field(default=None, max_length=256 * 1024)
    oidc_issuer: str | None = Field(default=None, max_length=2048)
    oidc_client_id: str | None = Field(default=None, max_length=255)
    oidc_client_secret: str | None = Field(default=None, max_length=4096)
    sso_groups_claim: str | None = Field(default=None, min_length=1, max_length=255)
    sso_trust_email: bool | None = None


class LlmMode(StrEnum):
    """Who decides which LLM a tenant's agents run on."""

    #: The platform-wide LLM of :class:`models.system_settings.SystemSettings`.
    system_default = "system_default"
    #: The model and key a ``super_admin`` enters for the tenant.
    super_admin = "super_admin"
    #: The model and key the tenant's own ``admin`` enters in Admin Settings.
    tenant_admin = "tenant_admin"


class TenantLlmFields(SQLModel):
    """The tenant's own LLM model and API key.

    Whoever may write them is decided by :attr:`TenantUpdate.llm_mode`: a
    ``super_admin`` always may, the tenant's ``admin`` only while the mode is
    :attr:`LlmMode.tenant_admin`. Set by a ``super_admin``, a field left empty
    falls back to the platform-wide LLM; set by the tenant's ``admin``, the model and
    a key of the tenant's own are both required, and the platform's LLM is never
    used: until both are set the tenant's agents do not run
    (:meth:`infrastructure.llm_settings.LlmSettingsResolver.resolve`).
    Both are ignored while the mode is :attr:`LlmMode.system_default`.

    ``llm_api_key`` is write-only, with the same semantics as
    :attr:`models.system_settings.SystemSettingsUpdate.smtp_password`: an
    **empty string** keeps the stored key and an explicit ``null`` clears it.
    """

    model_config = _alias_config
    #: ``litellm:<provider>/<model>`` or a bare Gemini model name.
    llm_model: ShortText | None = None
    llm_api_key: str | None = Field(default=None, max_length=4096)


class TenantSecretRefFields(SQLModel):
    """References to the tenant's own secrets, in place of a stored credential.

    Each names one entry of a :class:`models.secret.Secret` as ``NAME/KEY`` --
    local or Vault-backed -- and is resolved each time it is used, so a value
    rotated in Vault takes effect without touching A2Flow. A reference and the
    stored credential it stands in for are exclusive: setting one clears the
    other (:class:`services.tenant.TenantService`), and ``null`` clears the
    reference.

    Only the tenant's own ``admin`` sets these (:class:`AdminSettingsUpdate`),
    never a ``super_admin`` for the tenant: a tenant's developers can send its
    secrets to an MCP server of their choosing, so a key the platform pays for
    must never live in one.
    """

    model_config = _alias_config
    #: Stands in for :attr:`TenantSsoFields.oidc_client_secret`.
    oidc_client_secret_ref: SecretRef | None = None
    #: Stands in for :attr:`TenantLlmFields.llm_api_key`.
    llm_api_key_ref: SecretRef | None = None


class TenantUpdate(TenantGlobalVaultFields, TenantLlmFields):
    """Partial update payload for a Tenant — all fields are optional.

    ``name`` is intentionally absent: a tenant's name (slug) is immutable
    after creation, so it cannot be changed through the update endpoint. The
    tenant's own Vault connection is absent too: it is a tenant setting,
    changed through :class:`AdminSettingsUpdate`. The credential for the
    global Vault is here, since only a ``super_admin`` registers it. So is
    ``llm_mode``: whether the tenant's ``admin`` may set the tenant's LLM is
    the ``super_admin``'s call.
    """

    display_name: EntityName | None = None
    enabled: bool | None = None
    llm_mode: LlmMode | None = None
    #: Failed sign-ins within :attr:`login_lockout_minutes` that lock an
    #: account of this tenant.
    login_max_failures: LoginMaxFailures | None = None
    #: Minutes over which failures are counted and for which a locked account
    #: stays locked, measured from the oldest failure still counted.
    login_lockout_minutes: LoginLockoutMinutes | None = None
    #: Whether every member of this tenant must sign in with a password and a
    #: TOTP code. SSO sign-ins are exempt: the identity provider owns those.
    require_totp: bool | None = None
    #: Whether members of this tenant may issue personal access tokens to
    #: themselves from their profile. An ``admin`` may always issue one to
    #: anyone; turning this off stops new self-issued tokens only, not ones
    #: already issued (see :mod:`services.personal_access_token`).
    allow_user_pats: bool | None = None


class TenantCreate(TenantUpdate):
    """Creation payload for a Tenant with required fields."""

    display_name: EntityName
    name: TenantSlug
    #: New tenants are active by default.
    enabled: bool = True
    login_max_failures: LoginMaxFailures = DEFAULT_LOGIN_MAX_FAILURES
    login_lockout_minutes: LoginLockoutMinutes = DEFAULT_LOGIN_LOCKOUT_MINUTES
    require_totp: bool = Field(
        default=False, sa_column_kwargs={"server_default": sa_false()}
    )
    allow_user_pats: bool = Field(
        default=False, sa_column_kwargs={"server_default": sa_false()}
    )
    #: Left out of a create request, :attr:`models.system_settings.SystemSettingsUpdate.default_tenant_llm_mode`
    #: is used instead (:meth:`services.tenant.TenantService.create`); this
    #: default is only what a tenant row is built with when nothing decides.
    llm_mode: LlmMode = LlmMode.system_default


class Tenant(TenantCreate, TenantVaultFields, BaseEntity, table=True):
    """Database-persisted tenant: the top-level organizational boundary.

    ``display_name`` is a unique, human-readable label; ``name`` is a
    unique, URL-safe kebab-case identifier intended for use in paths or
    subdomains by later tasks. ``enabled`` supports deactivating a tenant
    without deleting it — and, transitively, without deleting or orphaning
    its users (see ``User.tenant_id``'s ``ON DELETE RESTRICT`` foreign key
    in :mod:`models.user`).

    The ``sso_*``, ``oidc_*`` and ``saml_*`` columns hold the tenant's single
    sign-on configuration (see :class:`TenantSsoFields`). Its ``admin`` sets
    them through :class:`AdminSettingsUpdate`; :class:`AdminSettings` reads
    them back without the client secret.
    """

    __tablename__ = "tenants"
    __table_args__ = (
        UniqueConstraint("display_name", name="uq_tenants_display_name"),
        Index("ix_tenants_display_name", "display_name"),
        UniqueConstraint("name", name="uq_tenants_name"),
        Index("ix_tenants_name", "name"),
    )

    #: The tenant's data key, wrapped with the master key: every ciphertext
    #: the tenant owns is encrypted with it. Generated with the row and never
    #: exposed through the API.
    data_key: str = Field(default_factory=new_data_key)
    #: Fernet ciphertext, never exposed through the API (every route responds
    #: with :class:`TenantRead`). Longer than the plaintext the update payload
    #: caps, so it is redeclared without that cap.
    vault_credential: str | None = None
    #: Fernet ciphertext, like :attr:`vault_credential`.
    global_vault_credential: str | None = None
    #: Fernet ciphertext of the tenant's LLM API key, like
    #: :attr:`vault_credential`.
    llm_api_key: str | None = None
    #: ``NAME/KEY`` of the secret entry holding the LLM API key, in place of
    #: :attr:`llm_api_key` (see :class:`TenantSecretRefFields`).
    llm_api_key_ref: str | None = None
    #: ``NAME/KEY`` of the secret entry holding the OIDC client secret, in place
    #: of :attr:`oidc_client_secret`.
    oidc_client_secret_ref: str | None = None
    #: Whether members of this tenant may sign in through its identity provider.
    sso_enabled: bool = False
    #: The protocol spoken to that provider.
    sso_protocol: SsoProtocol = SsoProtocol.oidc
    #: The SAML IdP's metadata document, as pasted (used with :attr:`SsoProtocol.saml`).
    saml_idp_metadata: str | None = None
    #: Issuer URL of the tenant's OIDC provider (the base of its discovery document).
    oidc_issuer: str | None = None
    #: Client id A2Flow is registered under at the provider.
    oidc_client_id: str | None = None
    #: Fernet ciphertext of the client secret, never exposed through the API.
    oidc_client_secret: str | None = None
    #: Name of the ID-token claim (OIDC) or assertion attribute (SAML) that
    #: lists the user's provider groups.
    sso_groups_claim: str = "groups"
    #: Whether the provider's email address is trusted to link an existing
    #: account that has the same email.
    sso_trust_email: bool = False


class AdminSettingsUpdate(
    TenantVaultFields, TenantSsoFields, TenantLlmFields, TenantSecretRefFields
):
    """Partial update of the settings a tenant's own ``admin`` may change.

    Exposed on ``PATCH /admin-settings``, which acts on the caller's tenant
    rather than on a tenant id: sign-in throttling and two-factor enforcement
    (``require_totp``), whether members may issue themselves personal access
    tokens (``allow_user_pats``), the tenant's own Vault, its
    single sign-on (OIDC or SAML) and -- only while a ``super_admin`` has set the tenant's
    :attr:`Tenant.llm_mode` to :attr:`LlmMode.tenant_admin` -- its LLM. The
    OIDC client secret and the LLM API key may each be entered or referenced
    from one of the tenant's secrets (:class:`TenantSecretRefFields`).
    """

    login_max_failures: LoginMaxFailures | None = None
    login_lockout_minutes: LoginLockoutMinutes | None = None
    require_totp: bool | None = None
    allow_user_pats: bool | None = None


def oidc_redirect_uri(app_base_url: str | None) -> str | None:
    """Return the OIDC callback URL to register at the identity provider.

    Args:
        app_base_url: The origin the sign-in happens at -- the platform's
            public base URL or a tenant's own subdomain of it -- or ``None``
            when there is none.

    Returns:
        ``None`` when no base URL is set, else the base URL (without a trailing
        slash) followed by the callback path.
    """
    if not app_base_url:
        return None
    return f"{app_base_url.rstrip('/')}/api/v1/auth/oidc/callback"


def saml_acs_url(app_base_url: str | None) -> str | None:
    """Return the SAML Assertion Consumer Service URL to register at the IdP.

    Args:
        app_base_url: The origin the sign-in happens at, as for
            :func:`oidc_redirect_uri`, or ``None`` when there is none.
    """
    if not app_base_url:
        return None
    return f"{app_base_url.rstrip('/')}/api/v1/auth/saml/acs"


def saml_sp_entity_id(app_base_url: str | None, tenant_name: str) -> str | None:
    """Return the SAML entity id A2Flow uses for ``tenant_name``.

    One per tenant, so two tenants may register at the same IdP; and always on
    the deployment's ``APP_BASE_URL``, so it does not change with the address a
    sign-in starts at. It identifies; nothing is served there.

    Args:
        app_base_url: The deployment's public base URL, or ``None``.
        tenant_name: The tenant's name (slug).
    """
    if not app_base_url:
        return None
    return f"{app_base_url.rstrip('/')}/api/v1/auth/saml/{tenant_name}"


class AdminSettings(SQLModel):
    """Read view of the settings a tenant's own ``admin`` may change.

    ``vault_credential_set``, ``oidc_client_secret_set`` and ``llm_api_key_set``
    report only whether a credential is stored, so the form can show it as
    configured without ever receiving it. ``oidc_redirect_uri`` is the callback
    URL the provider must allow, derived from the deployment's ``APP_BASE_URL``;
    ``oidc_subdomain_redirect_uri`` is the one for sign-ins started on the
    tenant's own subdomain of it, which the provider must also allow when the
    tenant uses that address. ``saml_sp_entity_id``, ``saml_acs_url`` and
    ``saml_subdomain_acs_url`` are their SAML counterparts.
    ``llm_mode`` tells the form whether to offer the LLM fields at all: only
    :attr:`LlmMode.tenant_admin` lets this ``admin`` set them. The
    ``*_ref`` fields are returned as they are: a reference names a secret, it
    holds no value.
    """

    model_config = _alias_config
    login_max_failures: int
    login_lockout_minutes: int
    require_totp: bool = False
    allow_user_pats: bool = False
    llm_mode: LlmMode = LlmMode.system_default
    llm_model: str | None = None
    #: Whether an LLM API key is stored. The key is never serialized.
    llm_api_key_set: bool = False
    #: ``NAME/KEY`` of the secret entry the LLM API key is read from, if any.
    llm_api_key_ref: str | None = None
    vault_addr: str | None = None
    vault_auth_method: VaultAuthMethod | None = None
    vault_role_id: str | None = None
    vault_approle_mount: str | None = None
    #: Whether a Vault credential is stored. The credential is never serialized.
    vault_credential_set: bool = False
    sso_enabled: bool = False
    sso_protocol: SsoProtocol = SsoProtocol.oidc
    saml_idp_metadata: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    #: Whether an OIDC client secret is stored. The secret is never serialized.
    oidc_client_secret_set: bool = False
    #: ``NAME/KEY`` of the secret entry the client secret is read from, if any.
    oidc_client_secret_ref: str | None = None
    sso_groups_claim: str = "groups"
    sso_trust_email: bool = False
    oidc_redirect_uri: str | None = None
    oidc_subdomain_redirect_uri: str | None = None
    saml_sp_entity_id: str | None = None
    saml_acs_url: str | None = None
    saml_subdomain_acs_url: str | None = None

    @classmethod
    def from_tenant(
        cls,
        tenant: Tenant,
        *,
        oidc_redirect_uri: str | None,
        oidc_subdomain_redirect_uri: str | None = None,
        saml_sp_entity_id: str | None = None,
        saml_acs_url: str | None = None,
        saml_subdomain_acs_url: str | None = None,
    ) -> "AdminSettings":
        """Project a tenant into its admin-managed settings.

        Args:
            tenant: The persisted tenant row.
            oidc_redirect_uri: The OIDC callback URL (see
                :func:`oidc_redirect_uri`), or ``None`` when the platform has
                no base URL.
            oidc_subdomain_redirect_uri: The OIDC callback URL on the
                tenant's own subdomain, or ``None`` when there is none.
            saml_sp_entity_id: The tenant's SAML entity id (see
                :func:`saml_sp_entity_id`), or ``None``.
            saml_acs_url: The SAML ACS URL (see :func:`saml_acs_url`), or ``None``.
            saml_subdomain_acs_url: The SAML ACS URL on the tenant's own
                subdomain, or ``None``.

        Returns:
            The settings, with ``vault_credential_set`` and
            ``oidc_client_secret_set`` in place of the credentials.
        """
        return cls(
            login_max_failures=tenant.login_max_failures,
            login_lockout_minutes=tenant.login_lockout_minutes,
            require_totp=tenant.require_totp,
            allow_user_pats=tenant.allow_user_pats,
            llm_mode=tenant.llm_mode,
            llm_model=tenant.llm_model,
            llm_api_key_set=bool(tenant.llm_api_key),
            llm_api_key_ref=tenant.llm_api_key_ref,
            vault_addr=tenant.vault_addr,
            vault_auth_method=tenant.vault_auth_method,
            vault_role_id=tenant.vault_role_id,
            vault_approle_mount=tenant.vault_approle_mount,
            vault_credential_set=bool(tenant.vault_credential),
            sso_enabled=tenant.sso_enabled,
            sso_protocol=tenant.sso_protocol,
            saml_idp_metadata=tenant.saml_idp_metadata,
            oidc_issuer=tenant.oidc_issuer,
            oidc_client_id=tenant.oidc_client_id,
            oidc_client_secret_set=bool(tenant.oidc_client_secret),
            oidc_client_secret_ref=tenant.oidc_client_secret_ref,
            sso_groups_claim=tenant.sso_groups_claim,
            sso_trust_email=tenant.sso_trust_email,
            oidc_redirect_uri=oidc_redirect_uri,
            oidc_subdomain_redirect_uri=oidc_subdomain_redirect_uri,
            saml_sp_entity_id=saml_sp_entity_id,
            saml_acs_url=saml_acs_url,
            saml_subdomain_acs_url=saml_subdomain_acs_url,
        )


class TenantRead(BaseEntity):
    """Read view of a Tenant, excluding its own Vault connection.

    The tenant's own Vault connection is a tenant setting (see
    :class:`AdminSettings`), so it is left out here. Its credential for the
    global Vault is reported only as ``global_vault_credential_set``, and its
    LLM API key only as ``llm_api_key_set``.
    """

    model_config = _alias_config
    display_name: str
    name: str
    enabled: bool
    login_max_failures: int = DEFAULT_LOGIN_MAX_FAILURES
    login_lockout_minutes: int = DEFAULT_LOGIN_LOCKOUT_MINUTES
    require_totp: bool = False
    allow_user_pats: bool = False
    global_vault_auth_method: VaultAuthMethod | None = None
    global_vault_role_id: str | None = None
    global_vault_approle_mount: str | None = None
    #: Whether a global Vault credential is stored. It is never serialized.
    global_vault_credential_set: bool = False
    llm_mode: LlmMode = LlmMode.system_default
    llm_model: str | None = None
    #: Whether an LLM API key is stored. The key is never serialized.
    llm_api_key_set: bool = False

    @classmethod
    def from_tenant(cls, tenant: Tenant) -> "TenantRead":
        """Build the read view of a tenant, dropping its Vault credentials.

        Args:
            tenant: The persisted tenant row.

        Returns:
            A read view carrying every field except the ``vault_*`` ones,
            ``global_vault_credential``, ``llm_api_key`` and
            ``llm_api_key_ref``, plus the ``global_vault_credential_set`` and
            ``llm_api_key_set`` flags derived from them (the latter set by a
            stored key or a reference alike).
        """
        exclude = set(TenantVaultFields.model_fields) | {
            "data_key",
            "global_vault_credential",
            "llm_api_key",
            "llm_api_key_ref",
        }
        return cls(
            **tenant.model_dump(exclude=exclude),
            global_vault_credential_set=bool(tenant.global_vault_credential),
            # A key the tenant's admin referenced from a secret is a key too.
            llm_api_key_set=bool(tenant.llm_api_key or tenant.llm_api_key_ref),
        )
