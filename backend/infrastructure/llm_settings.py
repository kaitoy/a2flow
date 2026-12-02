"""Which LLM a tenant's agents run on, and the key it is reached with.

There are two layers of stored settings:

* the platform-wide LLM (:class:`~models.system_settings.SystemSettings`
  ``llm_model`` / ``llm_api_key``), which ``SYSTEM_DEFAULT_LLM_MODEL`` and
  ``SYSTEM_DEFAULT_LLM_API_KEY`` overwrite at every startup when set (see
  :func:`infrastructure.bootstrap.apply_system_settings_env_overrides`), and
* a tenant's own (:class:`~models.tenant.Tenant` ``llm_*``), which applies only
  while its :class:`~models.tenant.LlmMode` is not ``system_default``.

How the two layers combine depends on who set the tenant's values. A
``super_admin`` may override the model or the key alone and inherit the other.
A tenant whose own ``admin`` sets its LLM (``tenant_admin`` mode) never uses
the platform's model or key: until the admin has entered both, its agents do
not run at all -- otherwise an admin could pick any model and bill it to the
platform, send the platform's key to another provider, or run the tenant on
the platform's account without anyone noticing.

The tenant's key is either stored encrypted with the tenant's data key
(``llm_api_key``, see :mod:`infrastructure.secret_cipher`) or referenced
from one of its secrets (``llm_api_key_ref``, set only by its ``admin``), which
is read on every resolution so a key rotated in Vault takes effect at once.

:class:`LlmSettingsResolver` folds them into one :class:`ResolvedLlm`. Nothing at
run time reads the environment: the variables above only ever reach the
database. The one exception is a key left empty at both layers -- then none is
passed, and the provider's own variable (``GOOGLE_API_KEY``, ``OPENAI_API_KEY``,
``AWS_BEARER_TOKEN_BEDROCK`` ...) is what litellm and google-genai read, as
before. Only the platform layer may get there: a tenant key that is present
but resolves to an empty or blank value is an error, since passing it on as
"no key" would run the tenant's chosen model on those environment credentials.
"""

from dataclasses import dataclass, field

from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.secret_cipher import SecretCipher, data_key_cipher
from infrastructure.secret_resolver import split_secret_ref, tenant_secret_resolver
from models.system_settings import SYSTEM_SETTINGS_ID, SystemSettings
from models.tenant import LlmMode, Tenant
from repositories.exceptions import LlmNotConfiguredError, SecretResolutionError

#: The model used when neither the tenant nor the platform names one.
DEFAULT_LLM_MODEL = "gemini-3.8-flash"


@dataclass(frozen=True)
class ResolvedLlm:
    """The LLM one tenant's agents run on.

    Frozen and hashable: :class:`infrastructure.agent.AgentRegistry` keys its
    cache on it, so an edit of the settings builds a new agent instead of
    reusing one that still carries the old model.

    Attributes:
        model: ``litellm:<provider>/<model>`` or a bare Gemini model name.
        api_key: The decrypted API key, or ``None`` to leave it to the
            provider's own environment variable. Left out of ``repr`` so it
            never reaches a log line.
    """

    model: str
    api_key: str | None = field(default=None, repr=False)


def _require_configured(tenant: Tenant) -> None:
    """Refuse a ``tenant_admin`` tenant that lacks its own model or key.

    Args:
        tenant: The tenant whose stored LLM settings are checked.

    Raises:
        LlmNotConfiguredError: If the tenant's admin sets its LLM and has not
            entered both a model and a key.
    """
    if tenant.llm_mode == LlmMode.tenant_admin and not (
        tenant.llm_model and (tenant.llm_api_key or tenant.llm_api_key_ref)
    ):
        raise LlmNotConfiguredError()


class LlmSettingsResolver:
    """Resolves the LLM a tenant runs on from the stored settings."""

    def __init__(self, session: AsyncSession, cipher: SecretCipher) -> None:
        """Store the session the settings rows are read through and the cipher.

        Args:
            session: The SQLModel async session to read the rows with.
            cipher: The master cipher, which decrypts the platform-wide API
                key. A tenant's own key is decrypted with its data key.
        """
        self._db = session
        self._cipher = cipher

    async def ensure_configured(self, tenant_id: str) -> None:
        """Fail fast when ``tenant_id``'s agents could not run on any LLM.

        The cheap half of :meth:`resolve`: it reads the tenant row only, with
        no decryption and no secret lookup, for a request that queues agent
        work and wants to refuse at once rather than fail in the background.

        Args:
            tenant_id: The tenant the agent would run for.

        Raises:
            LlmNotConfiguredError: If the tenant's admin sets its LLM and has
                not entered both a model and a key.
        """
        tenant = await self._db.get(Tenant, tenant_id)
        if tenant is not None:
            _require_configured(tenant)

    async def resolve(self, tenant_id: str) -> ResolvedLlm:
        """Return the LLM ``tenant_id``'s agents run on.

        In ``super_admin`` mode a field the tenant leaves empty falls back to
        the platform-wide one. In ``tenant_admin`` mode only the tenant's own
        model and key are used, and both are required. An empty platform-wide
        model falls back to :data:`DEFAULT_LLM_MODEL`.

        Args:
            tenant_id: The tenant the agent runs for.

        Returns:
            The model and the decrypted key (``None`` when neither layer has
            one).

        Raises:
            ValueError: If the stored key (or the tenant's data key) no longer
                decrypts because the master key changed, or the tenant's stored
                key is empty. Deliberately not swallowed: falling back to the
                platform's key would silently bill the wrong account.
            SecretResolutionError: If the tenant's key is referenced from a
                secret that cannot be resolved, or resolves to an empty or
                blank value -- not swallowed either, for the same reason.
            LlmNotConfiguredError: If the tenant's admin sets its LLM and has
                not entered both a model and a key.
        """
        system = await self._db.get(SystemSettings, SYSTEM_SETTINGS_ID)
        model = system.llm_model if system else None
        api_key = system.llm_api_key if system else None
        tenant = await self._db.get(Tenant, tenant_id)
        if tenant is not None and tenant.llm_mode != LlmMode.system_default:
            # With both halves present, a tenant_admin tenant gets its own below
            # and never the platform's.
            _require_configured(tenant)
            model = tenant.llm_model or model
            # An empty tenant key would reach the provider as "no key", which
            # litellm and google-genai answer with the deployment's own
            # environment credential -- so it is an error, never a fallback.
            if tenant.llm_api_key_ref:
                resolver = tenant_secret_resolver(self._db, tenant.id)
                key = await resolver.resolve_ref(tenant.llm_api_key_ref)
                if not key.strip():
                    name, _ = split_secret_ref(tenant.llm_api_key_ref)
                    raise SecretResolutionError(name, "the referenced entry is empty")
                return ResolvedLlm(model=model or DEFAULT_LLM_MODEL, api_key=key)
            if tenant.llm_api_key:
                key = data_key_cipher(tenant.data_key).decrypt(tenant.llm_api_key)
                if not key.strip():
                    raise ValueError("the tenant's stored LLM API key is empty")
                return ResolvedLlm(model=model or DEFAULT_LLM_MODEL, api_key=key)
        return ResolvedLlm(
            model=model or DEFAULT_LLM_MODEL,
            api_key=self._cipher.decrypt(api_key) if api_key else None,
        )
