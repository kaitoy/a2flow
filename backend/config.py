"""Centralized application configuration.

Collects every environment variable the running application reads (server
bind settings, CORS, database, agent skill store, LLM selection, admin
bootstrap, demo data, secret encryption, MCP registry,
platform SMTP bootstrap, the public base URL, and session auth) into a single :class:`Settings`
model instead of scattered ``os.getenv`` calls. Values with side-effecting
fallback behavior (random admin password generation, Fernet key
generation/persistence) are left to the modules that own that behavior; this
model only resolves the plain configuration value.

``scripts/export_openapi.py``'s ``OPENAPI_OUTPUT`` is intentionally excluded:
that script is a standalone dev-time CLI tool outside the running
application, and keeps reading its own environment variable directly.

``infrastructure/password.py``'s ``BCRYPT_ROUNDS`` is also intentionally
excluded and reads ``os.environ`` directly, uncached. ``hash_password`` is
invoked from test-fixture setup code (``tests/_seed.py``'s ``seed_users``,
via ``infrastructure.bootstrap.seed_system_user``) before many tests set
their own env vars in the test body; going through this module's
``lru_cache``d :func:`get_settings` there would build and freeze the whole
``Settings`` singleton at that early point, before those later
``monkeypatch.setenv`` calls (e.g. for ``ADMIN_PASSWORD``) take effect.
"""

import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from infrastructure.totp import normalize_secret


def _is_ip(host: str) -> bool:
    """Return whether ``host`` is an IP address literal rather than a DNS name."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


#: Fallback sliding idle timeout (8 hours) used when
#: ``SESSION_IDLE_TIMEOUT_SECONDS`` is unset or not a valid integer.
_DEFAULT_IDLE_TIMEOUT_SECONDS = 28800

#: How long (1 hour) a published skill revision directory is kept from pruning
#: regardless of whether anything references it. A workflow run reads the
#: skill's current ``commit_sha`` and inserts its WorkflowExecution row a moment
#: later; the grace window covers that gap, so a concurrent pull cannot delete
#: the revision the run just picked before the row naming it exists.
_DEFAULT_PRUNE_GRACE_SECONDS = 3600

#: Default per-request (connect/read) timeout, in seconds, for a skill clone's
#: HTTP requests. Bounds how long a slow or hanging remote can keep the sync
#: job stuck: the job holds the skill's advisory lock for the duration of the
#: clone, so an unbounded clone leaves the skill ``pending`` forever and, on
#: another replica, makes a pull of the same skill silently no-op (it skips
#: rather than waits when the lock is held, see ``_LOCK_WAIT_SECONDS`` in
#: ``services/agent_skill_sync.py``).
_DEFAULT_CLONE_TIMEOUT_SECONDS = 120

#: Largest single file (20 MiB) that may be attached to a workflow session.
#: Session files are stored as database blobs and are read whole, so this is
#: also the largest amount of memory one upload or download occupies. It is
#: sized for the working documents a run actually passes around -- exports,
#: logs, spreadsheets -- not for archives.
_DEFAULT_SESSION_FILE_MAX_BYTES = 20 * 1024 * 1024

#: Combined size (200 MiB) of every file one workflow session may hold. Files
#: live as long as their run does and cannot be deleted individually, so
#: without a ceiling a long-running session could grow without bound.
_DEFAULT_SESSION_FILES_MAX_TOTAL_BYTES = 200 * 1024 * 1024

#: Largest document (20 MiB) that may be uploaded to, or fetched for, a
#: knowledge base. Sources are stored as database blobs and converted to text
#: in memory, so this bounds both.
_DEFAULT_KNOWLEDGE_SOURCE_MAX_BYTES = 20 * 1024 * 1024

#: Characters of converted source text handed to the ingest agent per turn. A
#: longer document is read in parts of this size, one after another, so a large
#: manual does not overflow the model's context window.
_DEFAULT_KNOWLEDGE_INGEST_CHUNK_CHARS = 40_000

#: Per-request timeout, in seconds, for fetching a knowledge source's URL.
_DEFAULT_KNOWLEDGE_FETCH_TIMEOUT_SECONDS = 30

#: The deployment's local timezone. The operations metrics use it to decide
#: where a calendar day starts ("today" counts, the lead-time trend's daily
#: buckets), and the workflow agent reads a time written without an offset in
#: it. UTC is the safe default; a team working in one zone will want theirs.
_DEFAULT_TIMEZONE = "UTC"

#: Rate, in messages per second, at which the email queue worker hands messages
#: to the SMTP relay. Five a second is comfortably below what a typical relay
#: throttles at while still clearing thousands of messages an hour.
_DEFAULT_EMAIL_RATE_PER_SECOND = 5.0

#: How many messages one drain pass claims at a time. Also bounds how many
#: messages a sender that dies mid-pass leaves waiting on their lease.
_DEFAULT_EMAIL_BATCH_SIZE = 20

#: How long the worker waits before looking again once the queue comes up empty.
#: The floor on delivery latency for a notification produced while it sleeps.
_DEFAULT_EMAIL_POLL_INTERVAL_SECONDS = 5.0

#: How many delivery attempts a message gets before it becomes a dead letter.
#: With the backoff in ``services.email_queue_worker`` this covers roughly an
#: hour of relay downtime; raise it for a deployment that wants to ride out more.
_DEFAULT_EMAIL_MAX_ATTEMPTS = 9

#: How long delivered messages are kept before the worker purges them. They are
#: an audit trail of what went out, not queue state, so this is generous.
_DEFAULT_EMAIL_SENT_RETENTION_DAYS = 30

#: How long (1 hour) an MCP approval certificate stays valid after the approval
#: is granted. It bounds the window in which an approved task may call its bound
#: MCP tools: long enough for a task that waits on a slow upstream, short enough
#: that a leaked certificate stops being useful the same working hour.
_DEFAULT_TOOL_CERT_TTL_SECONDS = 3600

#: Clock-skew tolerance (60 seconds) for the proof-of-possession signature that
#: accompanies each proxied tool call. The signature covers a timestamp; a
#: signature older or newer than this is rejected.
_DEFAULT_POP_SIGNATURE_WINDOW_SECONDS = 60

#: Validity of the self-signed root CA that signs approval certificates. Ten
#: years, because rotation is not implemented yet and an expired root would
#: silently stop every approved task from calling its tools.
_DEFAULT_MCP_CA_VALIDITY_DAYS = 3650

#: Subject/issuer common name of the generated root CA.
_DEFAULT_MCP_CA_COMMON_NAME = "A2Flow MCP Approval CA"

#: Hostname the MCP proxy's listener is reached at on the internal network, and
#: therefore the ``dNSName`` its server certificate carries and the name the
#: backend verifies the handshake against.
_DEFAULT_MCP_PROXY_SERVER_NAME = "mcp-proxy"

#: Port the MCP proxy listens on. Not published to the host by ``compose.yml``:
#: only the backend has any business reaching it.
_DEFAULT_MCP_PROXY_PORT = 8443

#: Validity of the TLS material the backend issues for the hop between itself
#: and the MCP proxy. A year, reissued automatically well before it lapses --
#: unlike a tool certificate, nothing about this one bounds a grant.
_DEFAULT_MCP_TRANSPORT_CERT_VALIDITY_DAYS = 365

#: How long, in seconds, an MCP tool call may wait on a person answering the
#: server's question (an MCP elicitation) in the run's chat. Fifteen minutes:
#: long enough to notice the notification and come back to the chat, short
#: enough that a forgotten question does not hold a turn for the rest of the day.
_DEFAULT_MCP_ELICITATION_TIMEOUT_SECONDS = 900

#: Upper bound, in seconds, for one agent turn of a workflow session, counted
#: from the turn's start. An hour, so a turn whose tool call is waiting on a
#: person's answer (see ``_DEFAULT_MCP_ELICITATION_TIMEOUT_SECONDS``) is not cut
#: off by ag-ui-adk's own ten-minute default.
_DEFAULT_AGENT_TURN_TIMEOUT_SECONDS = 3600

#: Defaults keyed by field name for :meth:`Settings._fallback_positive_int`.
#: A validator shared across fields cannot read each field's own default, so
#: the mapping supplies it.
_POSITIVE_INT_DEFAULTS = {
    "mcp_tool_cert_ttl_seconds": _DEFAULT_TOOL_CERT_TTL_SECONDS,
    "mcp_tool_cert_signature_window_seconds": _DEFAULT_POP_SIGNATURE_WINDOW_SECONDS,
    "mcp_ca_validity_days": _DEFAULT_MCP_CA_VALIDITY_DAYS,
    "mcp_proxy_port": _DEFAULT_MCP_PROXY_PORT,
    "mcp_transport_cert_validity_days": _DEFAULT_MCP_TRANSPORT_CERT_VALIDITY_DAYS,
    "mcp_elicitation_timeout_seconds": _DEFAULT_MCP_ELICITATION_TIMEOUT_SECONDS,
    "agent_turn_timeout_seconds": _DEFAULT_AGENT_TURN_TIMEOUT_SECONDS,
}


class Settings(BaseSettings):
    """Typed, environment-driven application configuration.

    Fields are populated from process environment variables (matched
    case-insensitively by name) or, when unset, from ``backend/.env``.

    Attributes:
        host: Uvicorn bind host, used only by ``main.py``'s ``__main__`` block.
        port: Uvicorn bind port, used only by ``main.py``'s ``__main__`` block.
        reload: Whether that same ``__main__`` block enables uvicorn autoreload.
        cors_origins: Allowed CORS origins for the API. Left unset, it is
            ``app_base_url`` when that is set, else ``http://localhost:3000``.
        oidc_allowed_private_hosts: Hostnames a tenant's OIDC issuer URL may
            have even though they resolve to a private address (an on-premises
            identity provider). Comma-separated in the environment, lower-cased.
        db_url: Database URL selecting SQLite (default) or PostgreSQL.
        db_pool_size: Connections each PostgreSQL connection pool keeps open.
            A process has two such pools -- the request engine's and the ADK
            session service's -- so this counts twice toward its budget (see
            :func:`infrastructure.database.pool_kwargs`). Ignored on SQLite.
        db_max_overflow: Extra connections each of those pools may open on top
            of ``db_pool_size`` under load, closed again once returned.
        skills_dir: Root of the Agent Skill store, laid out as
            ``<skill_id>/<commit_sha>/``. This is durable state, not a cache:
            a WorkflowExecution pins the revision it started with, so wiping the
            directory leaves existing sessions unable to load their skill until
            an admin pulls again. In a horizontally scaled deployment it must
            be a volume shared by every replica.
        skills_prune_grace_seconds: How long an unreferenced skill revision
            directory is kept before a pull may prune it.
        skills_clone_timeout_seconds: Per-request timeout, in seconds, for a
            skill clone's HTTP requests against its repository.
        session_file_max_bytes: Largest single file that may be attached to a
            workflow session, in bytes. Enforced while the upload is read, so a
            larger body is refused rather than buffered.
        session_files_max_total_bytes: Combined size, in bytes, of every file
            one workflow session may hold. Files are removed only when their
            run is deleted, so this is what bounds a session's footprint.
        knowledge_source_max_bytes: Largest document, in bytes, that may be
            uploaded to a knowledge base or fetched from a source URL.
        knowledge_ingest_chunk_chars: Characters of converted source text the
            ingest agent reads per turn; longer documents are read in parts.
        knowledge_fetch_timeout_seconds: Per-request timeout, in seconds, for
            fetching a knowledge source's URL.
        system_default_llm_model: Platform-wide LLM selection, either a bare
            Gemini model name or a ``litellm:<provider>/<model>`` string.
            Applied to the system settings on every startup, like the
            ``smtp_*`` fields, by
            ``bootstrap.apply_system_settings_env_overrides``; left unset,
            the stored value (edited on the System Settings screen) is
            untouched. Nothing reads this at run time.
        system_default_llm_api_key: API key of that LLM, applied the same way
            and stored encrypted. When neither this nor a stored key is set,
            the provider's own variable (``GOOGLE_API_KEY``,
            ``OPENAI_API_KEY`` ...) is what litellm and google-genai read.
        default_tenant_llm_mode: Starting ``llm_mode`` for newly created
            tenants (``system_default``, ``super_admin``, or ``tenant_admin``),
            applied to system settings on every startup by
            ``bootstrap.apply_system_settings_env_overrides``; left unset, the
            stored value is untouched.
        max_tenants: Maximum number of tenants the deployment may hold,
            applied to system settings on every startup by
            ``bootstrap.apply_system_settings_env_overrides``; left unset, the
            stored value is untouched.
        role_description: Base role text fed into the system prompt builder.
        admin_password: Password for the seeded ``admin`` user inside the
            seeded ``Default`` tenant; a random password is generated by
            ``bootstrap.py`` when unset.
        root_password: Password for the seeded platform-wide ``root`` user
            (holds ``super_admin``, no tenant); a random password is
            generated by ``bootstrap.py`` when unset.
        root_totp_secret: Optional Base32 TOTP secret (at least 16 bytes /
            128 bits) for the seeded ``root`` user. When set,
            ``bootstrap.seed_root_user`` enables two-factor sign-in and stores
            the secret encrypted on initial creation; blank is treated as
            unset, and an invalid value stops startup.
        demo_aws_access_key_id: Value stored in the demo
            ``demo-aws-credentials`` secret when the demo dataset is loaded
            into the seeded ``Default`` tenant (see
            ``infrastructure/demo_data.py``). Every other tenant, and every
            unset ``demo_*`` credential, gets a placeholder instead. The same
            holds for the five settings below.
        demo_aws_secret_access_key: The matching AWS secret access key.
        demo_gcp_credentials_json: Google Cloud credential JSON (a service
            account key, or the authorized-user JSON ``gcloud auth
            application-default login`` writes), on one line, stored in the
            demo ``demo-gcp-credentials`` secret; the demo GKE MCP server
            mints its bearer token from it. A placeholder is stored when
            unset.
        demo_azure_tenant_id: Microsoft Entra tenant id of the service
            principal stored in the demo ``demo-azure-credentials`` secret; a
            placeholder is stored when unset.
        demo_azure_client_id: Client (application) id of that service
            principal; a placeholder is stored when unset.
        demo_azure_client_secret: Client secret of that service principal;
            a placeholder is stored when unset. The demo Azure MCP server
            authenticates to Key Vault with all three.
        secret_encryption_key: Fernet key for encrypting local secrets
            (first in the resolution precedence handled by ``secret_cipher.py``).
        secret_key_file: Path to the on-disk Fernet key file (second in that
            precedence).
        secret_encryption_key_fallbacks: Comma-separated previous master
            keys, accepted for decryption only while a master-key rotation
            re-encrypts what they protect (see
            :func:`infrastructure.bootstrap.rotate_master_key`).
        mcp_registry_url: Base URL of the official MCP registry.
        mcp_proxy_url: Base URL of the MCP proxy, the container that actually
            reaches registered MCP servers. Left unset — the default — the
            backend opens those connections itself, in its own process, which
            is what keeps a plain ``uvicorn main:app`` and the test suite
            working with nothing else running. Setting it is what moves stdio
            server spawns and outbound MCP traffic out of this container.
        mcp_proxy_tls_dir: Directory the backend *publishes* the proxy's TLS
            material into: the root CA's public certificate, plus the server
            certificate and key the proxy's listener presents. Mounted
            read-only by the proxy. Only written when ``mcp_proxy_url`` is set.
        mcp_backend_tls_dir: Directory the backend keeps its *own* client
            identity in. Deliberately not the directory above: the proxy runs
            user-registered MCP servers, and nothing that runs there should be
            able to read the key that speaks for the backend.
        mcp_proxy_server_name: Hostname the proxy is reached at, carried as the
            ``dNSName`` of its server certificate and verified during the
            handshake.
        mcp_proxy_port: Port the proxy's listener binds.
        mcp_sandbox_dir: Directory holding one home directory per tenant for
            sandboxed stdio MCP launches. Set, every stdio server runs in its
            own bubblewrap sandbox (see :mod:`infrastructure.mcp_sandbox`),
            with that tenant's directory as ``HOME``. Unset -- the default,
            for a local checkout on a machine without ``bwrap`` -- servers run
            unsandboxed. The MCP proxy refuses to start without it.
        mcp_transport_cert_validity_days: Validity of the TLS material above.
            Reissued automatically once less than 30 days remain.
        session_cookie_secure: Whether auth/CSRF cookies carry the ``Secure``
            attribute. Left unset, it follows ``app_base_url``'s scheme: on
            for ``https``, off otherwise (including when that is unset).
        signup_enabled: Whether a visitor may create their own tenant on the
            sign-up page, becoming its ``admin`` once they confirm the link
            mailed to them. Off by default: the endpoint is unauthenticated,
            so a deployment opts in. Takes effect only with ``app_base_url``
            set and email delivery configured (``services/signup.py``).
        session_idle_timeout_seconds: Sliding idle timeout, in seconds, for a
            login session.
        timezone: IANA name of the deployment's local timezone: where a
            calendar day starts for the operations metrics, and the zone a
            workflow task's time requirement without an offset is read in.
        app_base_url: Origin at which users reach this deployment in a
            browser -- scheme, host and an optional port, normalized without a
            trailing slash. The deep links in outgoing notification email and
            the OIDC redirect URI are built from it, an SSO sign-in hops to it
            before leaving for the identity provider, and it supplies the
            defaults of ``cors_origins`` and ``session_cookie_secure``. Set
            only from the environment; a value that is not a bare http(s)
            origin stops the application at startup, since every one of those
            uses would otherwise fail later and quietly. Unset, email links and
            single sign-on are off.
        smtp_enabled: Whether outbound notification email is enabled. Applied
            to the ``system_settings`` row on every startup by
            ``infrastructure.bootstrap.apply_system_settings_env_overrides``;
            left unset, the stored value is untouched. See that function's
            docstring for the full env-loading contract covering this and the
            other ``smtp_*`` fields below.
        smtp_host: SMTP relay hostname or IP.
        smtp_port: SMTP relay submission port.
        smtp_security: How the connection to the relay is secured (``none``,
            ``starttls``, or ``ssl``).
        smtp_username: SMTP relay username, if the relay requires authentication.
        smtp_password: SMTP relay password.
        smtp_from_email: "From" address on outgoing notification email.
        smtp_from_name: "From" display name on outgoing notification email.
        captcha_provider: Optional sign-up CAPTCHA provider (``none``,
            ``turnstile``, ``hcaptcha``, or ``recaptcha_enterprise``), applied
            to ``system_settings`` on every startup by
            ``bootstrap.apply_system_settings_env_overrides``.
        captcha_site_key: Public CAPTCHA widget site key.
        captcha_secret_key: Provider secret or Google Cloud API key, stored
            encrypted.
        captcha_project_id: Google Cloud project ID for reCAPTCHA Enterprise.
        captcha_recaptcha_mode: Evaluation mode for reCAPTCHA Enterprise
            (``checkbox`` or ``score``).
        captcha_min_score: Minimum acceptable risk score (``0.0`` to ``1.0``)
            for reCAPTCHA Enterprise score mode. Kept as a raw string so a
            non-numeric value is warned and skipped by
            ``bootstrap.apply_system_settings_env_overrides`` instead of
            aborting startup.
        email_worker_in_process: Whether the API process also drains the
            outgoing-email queue. True by default so a plain ``uvicorn main:app``
            delivers mail with nothing else running; a deployment that runs the
            dedicated ``worker`` process (see ``compose.yml``) sets it false.
            Leaving both on is safe — the ``email-queue`` advisory lock still
            elects exactly one sender — just pointless.
        email_send_rate_per_second: Messages per second handed to the SMTP
            relay; the worker pauses ``1 / rate`` before each send.
        session_runner_concurrency: Most workflow-session turns this process
            runs at once on the server's behalf -- a run's kickoff, and its
            resumption after an approval is decided (see
            :mod:`services.session_runner`). Each is a live LLM conversation,
            so this bounds a replica's concurrent model calls from runs nobody
            is watching.
        execution_max_parallel_sessions: Most ADK sessions one workflow run
            works in at once -- its main session plus the branch sessions
            forked when its task graph branches (see
            :mod:`services.execution_branching`). Once reached, further
            branches queue behind the session they would have forked from.
        mcp_elicitation_timeout_seconds: How long an MCP tool call may wait on
            the run's initiator answering the server's question in the chat
            (see :mod:`services.mcp_elicitation`). Once it lapses the question
            is marked expired and the server is told the person cancelled.
        agent_turn_timeout_seconds: Upper bound for one agent turn of a
            workflow session, counted from its start and handed to ag-ui-adk
            as ``execution_timeout_seconds``. Must leave room for
            ``mcp_elicitation_timeout_seconds``, since a turn whose tool call
            is waiting on a person is still running.
        email_queue_batch_size: How many messages one drain pass claims.
        email_queue_poll_interval_seconds: How long the worker sleeps when the
            queue is empty.
        email_max_attempts: Delivery attempts a message gets before it is kept
            as a dead letter.
        email_sent_retention_days: How long delivered messages are kept before
            the worker purges them.
    """

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    oidc_allowed_private_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=list
    )

    db_url: str = "sqlite:///a2flow.db"
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)

    skills_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent / ".skills"
    )
    skills_prune_grace_seconds: int = _DEFAULT_PRUNE_GRACE_SECONDS
    skills_clone_timeout_seconds: int = _DEFAULT_CLONE_TIMEOUT_SECONDS

    session_file_max_bytes: int = _DEFAULT_SESSION_FILE_MAX_BYTES
    session_files_max_total_bytes: int = _DEFAULT_SESSION_FILES_MAX_TOTAL_BYTES

    knowledge_source_max_bytes: int = _DEFAULT_KNOWLEDGE_SOURCE_MAX_BYTES
    knowledge_ingest_chunk_chars: int = _DEFAULT_KNOWLEDGE_INGEST_CHUNK_CHARS
    knowledge_fetch_timeout_seconds: int = _DEFAULT_KNOWLEDGE_FETCH_TIMEOUT_SECONDS

    system_default_llm_model: str | None = None
    system_default_llm_api_key: str | None = None
    default_tenant_llm_mode: str | None = None
    max_tenants: int | None = None
    role_description: str = "You are a helpful assistant."

    admin_password: str | None = None
    root_password: str | None = None
    root_totp_secret: str | None = None

    demo_aws_access_key_id: str | None = None
    demo_aws_secret_access_key: str | None = None
    demo_gcp_credentials_json: str | None = None
    demo_azure_tenant_id: str | None = None
    demo_azure_client_id: str | None = None
    demo_azure_client_secret: str | None = None

    secret_encryption_key: str | None = None
    secret_key_file: Path | None = None
    secret_encryption_key_fallbacks: str | None = None

    mcp_registry_url: str = "https://registry.modelcontextprotocol.io"

    mcp_tool_cert_ttl_seconds: int = _DEFAULT_TOOL_CERT_TTL_SECONDS
    mcp_tool_cert_signature_window_seconds: int = _DEFAULT_POP_SIGNATURE_WINDOW_SECONDS
    mcp_ca_common_name: str = _DEFAULT_MCP_CA_COMMON_NAME
    mcp_ca_validity_days: int = _DEFAULT_MCP_CA_VALIDITY_DAYS

    mcp_proxy_url: str | None = None
    mcp_proxy_tls_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent / ".mcp-tls"
    )
    mcp_backend_tls_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent / ".mcp-tls-backend"
    )
    mcp_proxy_server_name: str = _DEFAULT_MCP_PROXY_SERVER_NAME
    mcp_proxy_port: int = _DEFAULT_MCP_PROXY_PORT
    mcp_sandbox_dir: Path | None = None
    mcp_transport_cert_validity_days: int = _DEFAULT_MCP_TRANSPORT_CERT_VALIDITY_DAYS
    mcp_elicitation_timeout_seconds: int = _DEFAULT_MCP_ELICITATION_TIMEOUT_SECONDS
    agent_turn_timeout_seconds: int = _DEFAULT_AGENT_TURN_TIMEOUT_SECONDS

    session_cookie_secure: bool = False
    session_idle_timeout_seconds: int = _DEFAULT_IDLE_TIMEOUT_SECONDS
    signup_enabled: bool = False

    timezone: str = _DEFAULT_TIMEZONE

    app_base_url: str | None = None

    smtp_enabled: bool | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_security: str | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str | None = None

    captcha_provider: str | None = None
    captcha_site_key: str | None = None
    captcha_secret_key: str | None = None
    captcha_project_id: str | None = None
    captcha_recaptcha_mode: str | None = None
    captcha_min_score: str | None = None

    email_worker_in_process: bool = True
    session_runner_concurrency: int = Field(default=4, ge=1)
    execution_max_parallel_sessions: int = Field(default=4, ge=1)
    email_send_rate_per_second: float = _DEFAULT_EMAIL_RATE_PER_SECOND
    email_queue_batch_size: int = _DEFAULT_EMAIL_BATCH_SIZE
    email_queue_poll_interval_seconds: float = _DEFAULT_EMAIL_POLL_INTERVAL_SECONDS
    email_max_attempts: int = _DEFAULT_EMAIL_MAX_ATTEMPTS
    email_sent_retention_days: int = _DEFAULT_EMAIL_SENT_RETENTION_DAYS

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: Any) -> Any:
        """Split a comma-separated ``CORS_ORIGINS`` string into a stripped list."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",")]
        return value

    @field_validator("oidc_allowed_private_hosts", mode="before")
    @classmethod
    def _split_oidc_allowed_private_hosts(cls, value: Any) -> Any:
        """Split a comma-separated ``OIDC_ALLOWED_PRIVATE_HOSTS`` into lower-cased hosts."""
        if isinstance(value, str):
            return [h.strip().lower() for h in value.split(",") if h.strip()]
        return value

    @field_validator("session_idle_timeout_seconds", mode="before")
    @classmethod
    def _fallback_idle_timeout(cls, value: Any) -> Any:
        """Fall back to the default timeout on an unset or unparseable value.

        Mirrors the previous ``os.getenv`` + ``try/except ValueError`` behavior:
        a missing, empty, or non-integer value silently falls back rather than
        failing validation.
        """
        if value is None or value == "":
            return _DEFAULT_IDLE_TIMEOUT_SECONDS
        try:
            return int(value)
        except (TypeError, ValueError):
            return _DEFAULT_IDLE_TIMEOUT_SECONDS

    @field_validator("timezone", mode="before")
    @classmethod
    def _fallback_timezone(cls, value: Any) -> Any:
        """Fall back to UTC on an unset or unrecognized IANA timezone name.

        Follows :meth:`_fallback_idle_timeout` in preferring a working default
        over a hard validation failure: a typo in this setting should skew
        local times, not stop the whole application from starting.
        """
        if not isinstance(value, str) or not value:
            return _DEFAULT_TIMEZONE
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            return _DEFAULT_TIMEZONE
        return value

    @field_validator(
        "mcp_tool_cert_ttl_seconds",
        "mcp_tool_cert_signature_window_seconds",
        "mcp_ca_validity_days",
        "mcp_proxy_port",
        "mcp_transport_cert_validity_days",
        "mcp_elicitation_timeout_seconds",
        "agent_turn_timeout_seconds",
        mode="before",
    )
    @classmethod
    def _fallback_positive_int(cls, value: Any, info: ValidationInfo) -> Any:
        """Fall back to the field's default on an unset or unusable value.

        Follows :meth:`_fallback_idle_timeout`: an empty value from a compose or
        ConfigMap template, a typo, or a non-positive number falls back to the
        default rather than stopping the application from starting. A zero or
        negative certificate lifetime would make every approved task unable to
        call its tools, which is a worse failure than ignoring the setting.
        """
        default = _POSITIVE_INT_DEFAULTS[info.field_name or ""]
        if value is None or value == "":
            return default
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return default
        return parsed if parsed > 0 else default

    @field_validator("root_totp_secret", mode="before")
    @classmethod
    def _normalize_root_totp_secret(cls, value: Any) -> Any:
        """Normalize ``ROOT_TOTP_SECRET`` as canonical Base32, or ``None`` when blank.

        Blank or whitespace-only values are treated as unset so deploy
        templates (such as ``compose.yml``'s ``${ROOT_TOTP_SECRET:-}``) leave
        MFA disabled when the variable is not configured. Any non-blank value
        that is not valid Base32 of at least 16 bytes stops startup rather than
        silently booting ``root`` without two-factor authentication.
        """
        if value is None:
            return None
        if isinstance(value, str):
            if not value.strip():
                return None
            try:
                return normalize_secret(value)
            except ValueError:
                raise ValueError(
                    "ROOT_TOTP_SECRET must be a valid Base32 secret of at least "
                    "16 bytes (128 bits)"
                ) from None
        return value

    @field_validator("app_base_url", mode="before")
    @classmethod
    def _normalize_app_base_url(cls, value: Any) -> Any:
        """Accept a bare http(s) origin, drop a trailing slash, treat blank as unset.

        Blank is unset for the same reason as
        :meth:`_blank_system_settings_env_is_unset`. Anything else that is not
        ``scheme://host[:port]`` -- a path, a query, credentials, another
        scheme -- raises, so a mistyped value stops startup instead of
        producing broken email links and an SSO redirect URI no identity
        provider accepts.
        """
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            return value
        parts = urlsplit(value.strip())
        try:
            parts.port  # noqa: B018 -- raises ValueError on a malformed port
        except ValueError:
            parts = urlsplit("")
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError(
                "APP_BASE_URL must be an http(s) origin with no path, "
                "such as https://a2flow.example.com"
            )
        return f"{parts.scheme}://{parts.netloc}"

    @model_validator(mode="after")
    def _derive_from_app_base_url(self) -> Self:
        """Default ``session_cookie_secure`` and ``cors_origins`` from ``app_base_url``.

        Either one set explicitly is kept as it is, so a deployment can still
        allow extra origins or force the cookie flag.
        """
        if "session_cookie_secure" not in self.model_fields_set:
            self.session_cookie_secure = bool(
                self.app_base_url and self.app_base_url.startswith("https://")
            )
        if "cors_origins" not in self.model_fields_set and self.app_base_url:
            self.cors_origins = [self.app_base_url]
        return self

    def tenant_origin(self, tenant_name: str) -> str | None:
        """Return the origin of a tenant's own address, a subdomain of ``app_base_url``.

        Every tenant can be opened at ``<tenant name>.<host>`` (same scheme and
        port) wherever DNS routes it; an SSO sign-in started there also ends
        there, so its session cookie lands on that host.

        Args:
            tenant_name: The tenant's name, as typed or as stored.

        Returns:
            The origin, or ``None`` when ``app_base_url`` is unset, its host is
            an IP address (which has no subdomains), or ``tenant_name`` is not a
            valid tenant name -- so input such as ``evil.example/`` can never
            become a redirect target.
        """
        if not self.app_base_url:
            return None
        from models.constraints import TENANT_SLUG_PATTERN  # noqa: PLC0415 -- models imports config

        if _is_ip(urlsplit(self.app_base_url).hostname or "") or not (
            len(tenant_name) <= 63 and re.fullmatch(TENANT_SLUG_PATTERN, tenant_name)
        ):
            return None
        scheme, netloc = self.app_base_url.split("://", 1)
        return f"{scheme}://{tenant_name}.{netloc}"

    def tenant_from_host(self, hostname: str) -> str | None:
        """Return the tenant name a tenant's own address names.

        Args:
            hostname: The host the browser shows, without a port.

        Returns:
            The leading label when ``hostname`` is ``<label>.<app_base_url
            host>`` and :meth:`tenant_origin` accepts ``label``, whether or not
            such a tenant exists; else ``None``.
        """
        if not self.app_base_url:
            return None
        parent = "." + (urlsplit(self.app_base_url).hostname or "")
        host = hostname.lower()
        if not host.endswith(parent):
            return None
        label = host[: -len(parent)]
        return label if self.tenant_origin(label) else None

    @field_validator(
        "smtp_enabled",
        "smtp_host",
        "smtp_port",
        "smtp_security",
        "smtp_username",
        "smtp_password",
        "smtp_from_email",
        "smtp_from_name",
        "system_default_llm_model",
        "system_default_llm_api_key",
        "default_tenant_llm_mode",
        "max_tenants",
        "captcha_provider",
        "captcha_site_key",
        "captcha_secret_key",
        "captcha_project_id",
        "captcha_recaptcha_mode",
        "captcha_min_score",
        mode="before",
    )
    @classmethod
    def _blank_system_settings_env_is_unset(cls, value: Any) -> Any:
        """Treat an empty ``SMTP_*`` / ``SYSTEM_DEFAULT_LLM_*`` / ``CAPTCHA_*`` value as unset, not a parse/shape error.

        A deploy template (docker-compose, a Kubernetes ConfigMap) commonly
        emits every declared env var, blank, when a feature exists but isn't
        configured yet. Without this, an empty ``SMTP_PORT`` or
        ``SMTP_ENABLED`` would fail int/bool coercion right here and crash the
        whole application at startup — before
        ``infrastructure.bootstrap.apply_system_settings_env_overrides`` ever
        gets a chance to log a warning and skip just the offending env load —
        and a blank ``SMTP_HOST`` would be treated as
        "explicitly set to an invalid empty value" instead of "not
        configured". Mirrors :meth:`_fallback_idle_timeout`'s reasoning for
        the same class of problem.
        """
        if value == "":
            return None
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide cached :class:`Settings` singleton."""
    return Settings()
