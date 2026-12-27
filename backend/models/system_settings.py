"""Platform-wide system settings: the SMTP relay, the global Vault, and more.

A2Flow's notifications are otherwise in-app only — a row in ``notifications``
that the toolbar bell polls for. This table holds the configuration needed to
also deliver them by email: where to hand a message to, and what address to
send it from.

It also holds the address of the **global Vault**, which every tenant without
a Vault of its own (:class:`models.tenant.TenantVaultFields`) reads its
``vault``-type secrets from. There is no credential here: each tenant logs in
with one of its own (:class:`models.tenant.TenantGlobalVaultFields`), and the
Vault policies attached to it keep tenants apart (see
:mod:`infrastructure.vault_client`).

It also holds the address of the operator's **privacy policy**, which the
sign-in and sign-up pages link to so visitors can read how their name and email
address are used. That one field is public: the unauthenticated login-options
route returns it.

It also holds the optional **CAPTCHA** configuration used to protect
self-service sign-up (Cloudflare Turnstile, hCaptcha, or Google Cloud reCAPTCHA
Enterprise). ``captcha_provider`` defaults to ``none`` so deployments opt in.

The record is **platform-scoped, not tenant-scoped**: it inherits
:class:`~models.base.BaseEntity` alone, the same shape as
:class:`~models.tenant.Tenant`, and only a ``super_admin`` may read or write it.
Exactly one row ever exists — its primary key is pinned to
:data:`SYSTEM_SETTINGS_ID` and a check constraint makes that a database
invariant rather than a convention.

``smtp_password``, ``llm_api_key``, and ``captcha_secret_key`` follow the
write-only pattern of :class:`models.secret.Secret.entries` and
:class:`models.user.User.password`: they are stored as Fernet ciphertext
(encrypted in :class:`services.system_settings.SystemSettingsService`, never by
the repository) and never serialized to a client. Responses use
:class:`SystemSettingsRead`, which replaces each with a bare ``*_set`` flag so
the admin UI can tell "a secret is stored" from "no secret is stored" without
receiving either one.
"""

from enum import StrEnum

from pydantic import EmailStr
from pydantic.alias_generators import to_camel
from sqlalchemy import CheckConstraint
from sqlmodel import Field, SQLModel
from sqlmodel._compat import SQLModelConfig

from infrastructure.captcha import CaptchaProvider as CaptchaProvider
from infrastructure.captcha import RecaptchaMode as RecaptchaMode
from models.base import BaseEntity
from models.constraints import PersonName, PrivateHttpUrl, ShortText, SmtpHost
from models.tenant import LlmMode

_alias_config = SQLModelConfig(alias_generator=to_camel, populate_by_name=True)

#: Primary key of the single ``system_settings`` row. Fixed rather than
#: generated so every caller can address the record without first looking up
#: which id it happens to have.
SYSTEM_SETTINGS_ID = "00000000-0000-0000-0000-000000000001"

#: Default submission port, used when no port has been configured. 587 is the
#: RFC 6409 message-submission port, which pairs with ``starttls``.
DEFAULT_SMTP_PORT = 587

#: How many knowledge documents one tenant may have converting at once on each
#: server process, until a ``super_admin`` sets another number.
DEFAULT_KNOWLEDGE_CONVERSIONS_PER_TENANT = 2

#: Default minimum acceptable risk score for reCAPTCHA Enterprise score mode.
DEFAULT_CAPTCHA_MIN_SCORE = 0.5


class SmtpSecurity(StrEnum):
    """How the connection to the SMTP relay is secured."""

    #: Plain, unencrypted SMTP. Appropriate only for a relay on the loopback
    #: interface or inside a trusted network segment.
    none = "none"
    #: Connect in the clear, then upgrade with ``STARTTLS`` before authenticating.
    starttls = "starttls"
    #: Implicit TLS from the first byte (``SMTPS``, conventionally port 465).
    ssl = "ssl"


class SystemSettingsUpdate(SQLModel):
    """Partial update payload for the system settings — all fields are optional.

    Omitting ``smtp_password`` leaves the stored ciphertext untouched. Since
    clients never receive the stored value, an **empty string** carries the same
    meaning as omitting it — "keep the password already stored" — which is why
    the field is a plain ``str`` rather than a length-bounded alias. This
    mirrors :class:`models.secret.SecretUpdate.entries`. An explicit ``null``
    is the one way to actually clear it — a blank form field never produces
    one, since the field is either omitted or sent as ``""`` — so it is
    reserved for a deliberate "clear the password" action.

    The cross-field rules (which fields must be present once SMTP is enabled)
    are enforced against the merged result by
    :class:`services.system_settings.SystemSettingsService`, because a PATCH
    body alone cannot know the effective configuration.
    """

    model_config = _alias_config
    smtp_enabled: bool | None = None
    smtp_host: SmtpHost | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_security: SmtpSecurity | None = None
    smtp_username: ShortText | None = None
    smtp_password: str | None = Field(default=None, max_length=1024)
    smtp_from_email: EmailStr | None = None
    smtp_from_name: PersonName | None = None
    #: Address of the global Vault, used by every tenant that has no Vault of
    #: its own. Deliberately :data:`~models.constraints.PrivateHttpUrl`, not
    #: ``HttpUrl``: only a ``super_admin`` sets it, and a Vault typically lives
    #: on a private address the SSRF guard would refuse.
    vault_addr: PrivateHttpUrl | None = None
    #: The platform-wide LLM: ``litellm:<provider>/<model>`` or a bare Gemini
    #: model name. Empty falls back to :data:`infrastructure.llm_settings.DEFAULT_LLM_MODEL`.
    #: Overwritten at every startup by ``SYSTEM_DEFAULT_LLM_MODEL`` when that is
    #: set, see :func:`infrastructure.bootstrap.apply_system_settings_env_overrides`.
    llm_model: ShortText | None = None
    #: API key of the platform-wide LLM, write-only like ``smtp_password`` (an
    #: empty string keeps the stored key, ``null`` clears it). Empty falls back
    #: to the provider's own environment variable (``GOOGLE_API_KEY`` ...).
    llm_api_key: str | None = Field(default=None, max_length=4096)
    #: Most tenants the deployment may hold, counting every row of ``tenants``
    #: (disabled ones too). ``null`` means no limit. Enforced when a tenant is
    #: created, by a ``super_admin`` or through self-service sign-up; lowering it
    #: below the current count stops new tenants but removes none.
    max_tenants: int | None = Field(default=None, ge=1)
    #: How many knowledge documents one tenant may have converting at once on
    #: each server process (:func:`infrastructure.knowledge_extract.extract_markdown`);
    #: a source past it waits for one of its own tenant's conversions to end,
    #: never for another tenant's. ``null`` is ignored: the column cannot be
    #: empty.
    knowledge_conversions_per_tenant: int | None = Field(default=None, ge=1)
    #: Who sets the LLM of a tenant created without an explicit
    #: :attr:`models.tenant.TenantUpdate.llm_mode` -- by a ``super_admin`` or
    #: through self-service sign-up. Existing tenants are unaffected. ``null`` is
    #: ignored: the column cannot be empty.
    default_tenant_llm_mode: LlmMode | None = None
    #: Address of the operator's privacy policy, linked from the sign-in and
    #: sign-up pages; ``null`` shows no link. :data:`~models.constraints.PrivateHttpUrl`
    #: because the server never fetches it (an intranet page is fine) and its
    #: ``http(s)://`` pattern keeps a ``javascript:`` URL out of the link.
    privacy_policy_url: PrivateHttpUrl | None = None
    #: CAPTCHA provider protecting self-service sign-up. ``null`` is ignored:
    #: the column cannot be empty.
    captcha_provider: CaptchaProvider | None = None
    #: Public site key rendered by the client-side CAPTCHA widget.
    captcha_site_key: ShortText | None = None
    #: Provider secret or Google Cloud API key, write-only like
    #: ``smtp_password`` (an empty string keeps the stored key, ``null``
    #: clears it).
    captcha_secret_key: str | None = Field(default=None, max_length=4096)
    #: Google Cloud project ID required when ``captcha_provider`` is
    #: ``recaptcha_enterprise``.
    captcha_project_id: ShortText | None = None
    #: Assessment mode for Google Cloud reCAPTCHA Enterprise. ``null`` is
    #: ignored: the column cannot be empty.
    captcha_recaptcha_mode: RecaptchaMode | None = None
    #: Minimum acceptable risk score (``0.0`` to ``1.0``) for reCAPTCHA
    #: Enterprise score mode. ``null`` is ignored: the column cannot be empty.
    captcha_min_score: float | None = Field(default=None, ge=0.0, le=1.0)


class SystemSettings(SystemSettingsUpdate, BaseEntity, table=True):
    """The single, database-persisted row of platform-wide settings.

    Not tenant-scoped: these settings apply to every tenant on the deployment.
    ``smtp_password``, ``llm_api_key``, and ``captcha_secret_key`` hold Fernet
    ciphertext and are never exposed through the API — every route responds
    with :class:`SystemSettingsRead`.
    """

    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint(
            f"id = '{SYSTEM_SETTINGS_ID}'", name="ck_system_settings_singleton"
        ),
    )

    #: Email delivery is opt-in: a fresh deployment keeps notifications in-app
    #: until an operator has configured and verified a relay.
    smtp_enabled: bool = False
    smtp_port: int = DEFAULT_SMTP_PORT
    smtp_security: SmtpSecurity = SmtpSecurity.starttls
    #: Fernet ciphertext, longer than the plaintext the update payload caps, so
    #: redeclared without that cap.
    llm_api_key: str | None = None
    #: Redeclared non-nullable: a fresh deployment keeps the LLM on the system's.
    default_tenant_llm_mode: LlmMode = LlmMode.system_default
    #: Redeclared non-nullable, with the default a fresh deployment starts at.
    knowledge_conversions_per_tenant: int = DEFAULT_KNOWLEDGE_CONVERSIONS_PER_TENANT
    #: CAPTCHA is opt-in: disabled until an operator chooses a provider.
    captcha_provider: CaptchaProvider = CaptchaProvider.none
    #: Fernet ciphertext, longer than the plaintext the update payload caps, so
    #: redeclared without that cap.
    captcha_secret_key: str | None = None
    #: Redeclared non-nullable: checkbox mode is the default for reCAPTCHA Enterprise.
    captcha_recaptcha_mode: RecaptchaMode = RecaptchaMode.checkbox
    #: Redeclared non-nullable, with the default score threshold.
    captcha_min_score: float = DEFAULT_CAPTCHA_MIN_SCORE


class SystemSettingsRead(BaseEntity):
    """Read view of the system settings, excluding write-only secrets.

    ``smtp_password_set``, ``llm_api_key_set``, and ``captcha_secret_key_set``
    report only whether a secret is stored, so the admin UI can show each field
    as already configured without ever receiving the value — the same shape as
    :attr:`models.secret.SecretRead.keys`.
    """

    model_config = _alias_config
    smtp_enabled: bool = False
    smtp_host: str | None = None
    smtp_port: int = DEFAULT_SMTP_PORT
    smtp_security: SmtpSecurity = SmtpSecurity.starttls
    smtp_username: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str | None = None
    #: Whether a password is stored. The password itself is never serialized.
    smtp_password_set: bool = False
    vault_addr: str | None = None
    llm_model: str | None = None
    #: Whether an LLM API key is stored. The key itself is never serialized.
    llm_api_key_set: bool = False
    max_tenants: int | None = None
    knowledge_conversions_per_tenant: int = DEFAULT_KNOWLEDGE_CONVERSIONS_PER_TENANT
    default_tenant_llm_mode: LlmMode = LlmMode.system_default
    privacy_policy_url: str | None = None
    captcha_provider: CaptchaProvider = CaptchaProvider.none
    captcha_site_key: str | None = None
    #: Whether a CAPTCHA secret key is stored. The key itself is never serialized.
    captcha_secret_key_set: bool = False
    captcha_project_id: str | None = None
    captcha_recaptcha_mode: RecaptchaMode = RecaptchaMode.checkbox
    captcha_min_score: float = DEFAULT_CAPTCHA_MIN_SCORE

    @classmethod
    def from_settings(cls, settings: SystemSettings) -> "SystemSettingsRead":
        """Build the read view of the stored settings, dropping the secrets.

        Args:
            settings: The persisted (or default, unsaved) settings row.

        Returns:
            A read view carrying every field except ``smtp_password``,
            ``llm_api_key``, and ``captcha_secret_key``, plus the corresponding
            ``*_set`` flags derived from them.
        """
        return cls(
            **settings.model_dump(
                exclude={"smtp_password", "llm_api_key", "captcha_secret_key"}
            ),
            smtp_password_set=bool(settings.smtp_password),
            llm_api_key_set=bool(settings.llm_api_key),
            captcha_secret_key_set=bool(settings.captcha_secret_key),
        )
