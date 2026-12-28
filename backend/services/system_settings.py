"""Use case service for the platform-wide SystemSettings record.

Holds the two rules the router must not repeat and the repository must not see:

* **Encryption.** ``smtp_password``, ``llm_api_key``, and ``captcha_secret_key``
  reach the repository as Fernet ciphertext and never as plaintext, the same
  split :class:`services.secret.SecretService` uses. An empty submitted value
  means "keep the stored ciphertext", so the admin UI can render each field
  blank without wiping the saved secret on every save; an explicit ``null``
  clears it instead, for a deliberate "clear the secret" action.
* **Merged-result validation.** A PATCH body alone cannot tell whether the
  resulting configuration is usable — enabling delivery or CAPTCHA requires
  fields that may already be stored. Only the service can compute the merge,
  so :class:`SystemSettingsValidationError` is raised here rather than by a
  model validator.

:meth:`SystemSettingsService.resolve_smtp` is the read side of the same split:
it decrypts once and hands back an :class:`~infrastructure.email_sender.SmtpConfig`,
or ``None`` when delivery is switched off or not configured — which is how every
caller decides not to send. :meth:`SystemSettingsService.resolve_captcha`
returns a decrypted :class:`~infrastructure.captcha.CaptchaConfig` or ``None``
when disabled, and fails closed with :class:`CaptchaUnavailableError` if
enabled but incomplete or undecryptable.
"""

import logging

from infrastructure.captcha import (
    CaptchaConfig,
    CaptchaProvider,
    CaptchaPublicConfig,
)
from infrastructure.email_sender import SmtpConfig
from infrastructure.secret_cipher import SecretCipher
from models.system_settings import (
    SYSTEM_SETTINGS_ID,
    SystemSettings,
    SystemSettingsRead,
    SystemSettingsUpdate,
)
from repositories.exceptions import (
    CaptchaUnavailableError,
    NotFoundError,
    SystemSettingsValidationError,
)
from repositories.system_settings import SystemSettingsRepository
from services.llm_settings import prepare_llm_fields

logger = logging.getLogger(__name__)


class SystemSettingsService:
    """Application service orchestrating SystemSettings reads and updates."""

    def __init__(self, repo: SystemSettingsRepository, cipher: SecretCipher) -> None:
        """Initialize the service.

        Args:
            repo: Repository providing SystemSettings persistence.
            cipher: Cipher used to encrypt the SMTP password before storage and
                decrypt it when resolving a send configuration.
        """
        self._repo = repo
        self._cipher = cipher

    async def get(self) -> SystemSettings:
        """Return the settings row.

        Returns:
            The single settings record.

        Raises:
            NotFoundError: If the row is missing, which means the startup seed
                (:func:`infrastructure.bootstrap.seed_system_settings`) did not
                run against this database.
        """
        settings = await self._repo.get()
        if settings is None:
            raise NotFoundError("SystemSettings", SYSTEM_SETTINGS_ID)
        return settings

    async def update(
        self, data: SystemSettingsUpdate, *, user_id: str
    ) -> SystemSettings:
        """Apply a partial update, encrypting the password and validating the result.

        Args:
            data: Fields to apply. An unset or empty ``smtp_password``,
                ``llm_api_key``, or ``captcha_secret_key`` keeps the stored
                ciphertext; an explicit ``None`` clears it. The CAPTCHA secret
                is also cleared whenever the resulting provider is ``none``.
            user_id: The acting user, recorded as ``updated_by``.

        Returns:
            The updated settings row.

        Raises:
            SystemSettingsValidationError: If the merged result would enable
                email delivery or CAPTCHA without a usable configuration.
            NotFoundError: If the settings row is missing.
        """
        current = await self.get()
        payload = data.model_dump(exclude_unset=True)
        # Distinguish "key present" from "value truthy": an admitted empty
        # string keeps what is stored (a blank field in the admin form is
        # non-destructive), while an explicit `null` -- unreachable from a
        # blank form field, which always omits the key instead -- clears it.
        if "smtp_password" in payload:
            password = payload["smtp_password"]
            if password:
                payload["smtp_password"] = self._cipher.encrypt(password)
            elif password is not None:
                payload.pop("smtp_password")
        if "captcha_site_key" in payload and isinstance(
            payload["captcha_site_key"], str
        ):
            payload["captcha_site_key"] = payload["captcha_site_key"].strip() or None
        if "captcha_project_id" in payload and isinstance(
            payload["captcha_project_id"], str
        ):
            payload["captcha_project_id"] = (
                payload["captcha_project_id"].strip() or None
            )
        if "captcha_secret_key" in payload:
            captcha_secret = payload["captcha_secret_key"]
            if isinstance(captcha_secret, str):
                if captcha_secret != "" and not captcha_secret.strip():
                    raise SystemSettingsValidationError(
                        "captchaSecretKey cannot be blank"
                    )
                if captcha_secret:
                    payload["captcha_secret_key"] = self._cipher.encrypt(captcha_secret)
                else:
                    payload.pop("captcha_secret_key")
        # Non-nullable columns: an explicit null means "leave as is".
        for field in (
            "default_tenant_llm_mode",
            "knowledge_conversions_per_tenant",
            "captcha_provider",
            "captcha_recaptcha_mode",
            "captcha_min_score",
        ):
            if payload.get(field, 0) is None:
                payload.pop(field)
        # A secret belongs to one provider. With none selected nothing records
        # whose it is, so keeping it would hand it to whichever comes next.
        provider = payload.get("captcha_provider", current.captcha_provider)
        if provider == CaptchaProvider.none:
            payload["captcha_secret_key"] = None
        prepare_llm_fields(payload, self._cipher)
        _assert_usable(current, payload)
        return await self._repo.update(
            SystemSettingsUpdate.model_construct(**payload), user_id=user_id
        )

    async def privacy_policy_url(self) -> str | None:
        """Return the privacy policy address the sign-in pages link to.

        Returns:
            The configured URL, or ``None`` when none is set or the settings row
            is missing -- the sign-in page must still load then, so unlike
            :meth:`get` this never raises.
        """
        settings = await self._repo.get()
        return settings.privacy_policy_url if settings else None

    def to_read(self, settings: SystemSettings) -> SystemSettingsRead:
        """Project the settings row onto its secret-free read view.

        Args:
            settings: The persisted settings row.

        Returns:
            The read view carrying ``*_set`` flags in place of stored secrets.
        """
        return SystemSettingsRead.from_settings(settings)

    async def public_captcha(self) -> CaptchaPublicConfig | None:
        """Return the public CAPTCHA widget configuration when enabled and complete.

        Returns:
            A :class:`~infrastructure.captcha.CaptchaPublicConfig` when the
            settings row exists, ``captcha_provider`` is not ``none``, and the
            provider's required fields (including a stored secret key) are
            present; otherwise ``None``.
        """
        settings = await self._repo.get()
        if settings is None or settings.captcha_provider == CaptchaProvider.none:
            return None
        site_key = (settings.captcha_site_key or "").strip()
        secret_ciphertext = (settings.captcha_secret_key or "").strip()
        if not site_key or not secret_ciphertext:
            return None
        if settings.captcha_provider == CaptchaProvider.turnstile:
            return CaptchaPublicConfig(
                provider="turnstile",
                site_key=site_key,
                recaptcha_mode=None,
            )
        if settings.captcha_provider == CaptchaProvider.hcaptcha:
            return CaptchaPublicConfig(
                provider="hcaptcha",
                site_key=site_key,
                recaptcha_mode=None,
            )
        if settings.captcha_provider == CaptchaProvider.recaptcha_enterprise:
            project_id = (settings.captcha_project_id or "").strip()
            if not project_id:
                return None
            return CaptchaPublicConfig(
                provider="recaptcha_enterprise",
                site_key=site_key,
                recaptcha_mode=settings.captcha_recaptcha_mode,
            )
        return None

    async def resolve_captcha(self) -> CaptchaConfig | None:
        """Return a decrypted CAPTCHA verification configuration, or ``None``.

        Fails closed whenever CAPTCHA is enabled: missing required fields or an
        undecryptable secret key logs an ``ERROR`` and raises
        :class:`CaptchaUnavailableError` instead of returning ``None``.

        Returns:
            The resolved :class:`~infrastructure.captcha.CaptchaConfig`, or
            ``None`` when the settings row is missing or ``captcha_provider``
            is :attr:`~infrastructure.captcha.CaptchaProvider.none`.

        Raises:
            CaptchaUnavailableError: If CAPTCHA is enabled but required fields
                are missing or the stored secret key cannot be decrypted.
        """
        settings = await self._repo.get()
        if settings is None or settings.captcha_provider == CaptchaProvider.none:
            return None
        site_key = (settings.captcha_site_key or "").strip()
        secret_ciphertext = (settings.captcha_secret_key or "").strip()
        if not site_key or not secret_ciphertext:
            logger.error(
                "CAPTCHA provider %s is enabled but site key or secret key is missing.",
                settings.captcha_provider.value,
            )
            raise CaptchaUnavailableError(
                "CAPTCHA is enabled but site key or secret key is missing"
            )
        project_id = (settings.captcha_project_id or "").strip() or None
        if (
            settings.captcha_provider == CaptchaProvider.recaptcha_enterprise
            and project_id is None
        ):
            logger.error(
                "CAPTCHA provider recaptcha_enterprise is enabled but project ID is missing."
            )
            raise CaptchaUnavailableError(
                "reCAPTCHA Enterprise is enabled but project ID is missing"
            )
        try:
            secret_key = self._cipher.decrypt(secret_ciphertext)
        except ValueError as exc:
            logger.error(
                "Stored CAPTCHA secret key could not be decrypted; sign-up "
                "verification fails closed until it is set again."
            )
            raise CaptchaUnavailableError(
                "stored CAPTCHA secret key could not be decrypted"
            ) from exc
        if not secret_key.strip():
            logger.error(
                "Stored CAPTCHA secret key is blank; sign-up verification fails "
                "closed until it is set again."
            )
            raise CaptchaUnavailableError("stored CAPTCHA secret key is blank")
        return CaptchaConfig(
            provider=settings.captcha_provider,
            site_key=site_key,
            secret_key=secret_key,
            project_id=project_id,
            recaptcha_mode=settings.captcha_recaptcha_mode,
            min_score=settings.captcha_min_score,
        )

    async def resolve_smtp(self) -> SmtpConfig | None:
        """Return a ready-to-send SMTP configuration, or ``None`` if unavailable.

        Returns:
            The resolved configuration with the password decrypted, or ``None``
            when delivery is disabled, the settings row is missing, or the
            stored password cannot be decrypted (which means the Fernet key
            changed since it was saved — see
            :mod:`infrastructure.secret_cipher`).
        """
        settings = await self._repo.get()
        if settings is None or not settings.smtp_enabled:
            return None
        if not settings.smtp_host or not settings.smtp_from_email:
            return None
        password: str | None = None
        if settings.smtp_password:
            try:
                password = self._cipher.decrypt(settings.smtp_password)
            except ValueError:
                logger.error(
                    "Stored SMTP password could not be decrypted; email delivery "
                    "is disabled until it is set again."
                )
                return None
        return SmtpConfig(
            host=settings.smtp_host,
            port=settings.smtp_port,
            security=settings.smtp_security,
            username=settings.smtp_username or None,
            password=password,
            from_email=settings.smtp_from_email,
            from_name=settings.smtp_from_name or None,
        )


def _has_text(value: object) -> bool:
    """Return True when ``value`` is a string with non-whitespace characters."""
    return isinstance(value, str) and bool(value.strip())


def _assert_usable(current: SystemSettings, payload: dict[str, object]) -> None:
    """Reject an update whose merged result would leave enabled features unusable.

    Args:
        current: The stored settings row before the update.
        payload: The fields the caller actually set, secrets already encrypted.

    Raises:
        SystemSettingsValidationError: If SMTP or CAPTCHA would be enabled
            without its required fields, or if switching active CAPTCHA
            providers omits fresh keys.
    """

    def merged(field: str) -> object:
        return payload[field] if field in payload else getattr(current, field)

    if merged("smtp_enabled"):
        if not merged("smtp_host"):
            raise SystemSettingsValidationError(
                "smtpHost is required when email delivery is enabled"
            )
        if not merged("smtp_from_email"):
            raise SystemSettingsValidationError(
                "smtpFromEmail is required when email delivery is enabled"
            )
        if merged("smtp_username") and not merged("smtp_password"):
            raise SystemSettingsValidationError(
                "smtpPassword is required when smtpUsername is set"
            )

    provider = merged("captcha_provider")
    if provider == CaptchaProvider.none:
        return
    if (
        current.captcha_provider != CaptchaProvider.none
        and provider != current.captcha_provider
    ):
        if not _has_text(payload.get("captcha_site_key")):
            raise SystemSettingsValidationError(
                "captchaSiteKey must be provided when switching CAPTCHA providers"
            )
        if not _has_text(payload.get("captcha_secret_key")):
            raise SystemSettingsValidationError(
                "captchaSecretKey must be provided when switching CAPTCHA providers"
            )
    if not _has_text(merged("captcha_site_key")):
        raise SystemSettingsValidationError(
            "captchaSiteKey is required when CAPTCHA is enabled"
        )
    if not _has_text(merged("captcha_secret_key")):
        raise SystemSettingsValidationError(
            "captchaSecretKey is required when CAPTCHA is enabled"
        )
    if provider == CaptchaProvider.recaptcha_enterprise and not _has_text(
        merged("captcha_project_id")
    ):
        raise SystemSettingsValidationError(
            "captchaProjectId is required for Google Cloud reCAPTCHA Enterprise"
        )
