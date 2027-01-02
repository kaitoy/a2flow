"""Domain exceptions raised by repository implementations.

Every class here maps to one HTTP error response: ``code`` is the envelope's
error code, ``http_status`` the HTTP status, and :meth:`HttpMappedError.details`
the envelope's ``details`` block. ``routers/exception_handlers.py`` renders
them all through one handler, so adding an error means adding a class here
and nothing else.
"""

import logging
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


class HttpMappedError(Exception):
    """Base class for every error the API renders as an error envelope."""

    #: The envelope's ``error.code``.
    code: ClassVar[str] = "INTERNAL_ERROR"
    #: The HTTP status the envelope is returned with.
    http_status: ClassVar[int] = 500

    def details(self) -> dict[str, Any] | None:
        """Return the envelope's ``details`` block, or ``None`` for none."""
        return None

    def public_message(self) -> str:
        """Return the message sent to the client.

        Defaults to ``str(self)``. Errors whose message quotes raw internals
        (a caught exception's text, a relay banner) override this with a fixed
        sentence and log the internals through :meth:`log` instead.
        """
        return str(self)

    def log(self) -> None:
        """Log what the client is not told. A no-op unless overridden."""


class RepositoryError(HttpMappedError):
    """Base class for all repository errors."""


class UnauthorizedError(HttpMappedError):
    """Raised when a request lacks a valid authenticated session.

    Mapped to HTTP 401 with the ``UNAUTHENTICATED`` error code. The message is
    intentionally generic to avoid leaking whether a username exists.
    """

    code = "UNAUTHENTICATED"
    http_status = 401

    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message)


class CsrfError(HttpMappedError):
    """Raised when a state-changing request fails CSRF validation.

    Mapped to HTTP 403 with the ``CSRF_FAILED`` error code.
    """

    code = "CSRF_FAILED"
    http_status = 403

    def __init__(self, message: str = "CSRF validation failed") -> None:
        super().__init__(message)


class TooManyLoginAttemptsError(HttpMappedError):
    """Raised when login is refused because of too many recent failures.

    Mapped to HTTP 429 with the ``TOO_MANY_LOGIN_ATTEMPTS`` error code. Raised
    by ``AuthService.login`` before the password is checked, once the
    submitted account has hit its tenant's failure limit.
    """

    code = "TOO_MANY_LOGIN_ATTEMPTS"
    http_status = 429

    def __init__(self, retry_after_seconds: int) -> None:
        """Initialize the error.

        Args:
            retry_after_seconds: Seconds until the oldest counted failure
                leaves the window and a new attempt is accepted.
        """
        minutes = max(1, -(-retry_after_seconds // 60))
        super().__init__(
            "Too many failed sign-in attempts. "
            f"Try again in {minutes} minute{'s' if minutes != 1 else ''}."
        )
        self.retry_after_seconds = retry_after_seconds
        self.minutes = minutes

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block: the whole minutes to wait.

        The GUI shows them in its translation of the error, which outside
        English replaces the message above.
        """
        return {"minutes": self.minutes}


class TooManySignupRequestsError(HttpMappedError):
    """Raised when a sign-up confirmation was mailed to the same address too recently.

    Mapped to HTTP 429 with the ``TOO_MANY_SIGNUP_REQUESTS`` error code. Raised
    by ``SignupService.request`` so the unauthenticated sign-up form cannot be
    used to flood someone else's inbox.
    """

    code = "TOO_MANY_SIGNUP_REQUESTS"
    http_status = 429

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__(
            "A confirmation email was just sent to this address. "
            "Wait a minute and try again."
        )


class TenantLimitReachedError(HttpMappedError):
    """Raised when creating a tenant would exceed the deployment's tenant limit.

    Mapped to HTTP 409 with the ``TENANT_LIMIT_REACHED`` error code. The limit
    is ``system_settings.max_tenants``; raised by ``TenantService.create`` and
    by ``SignupService`` (both ``request`` and ``complete``).
    """

    code = "TENANT_LIMIT_REACHED"
    http_status = 409

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("The maximum number of tenants has been reached.")


class InvalidSignupLinkError(HttpMappedError):
    """Raised when a sign-up confirmation link is unknown, already used, or expired.

    Mapped to HTTP 422 with the ``INVALID_SIGNUP_LINK`` error code. The three
    cases share one message: none of them can be completed, and the remedy --
    signing up again -- is the same.
    """

    code = "INVALID_SIGNUP_LINK"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__(
            "This sign-up link is invalid or has expired. Please sign up again."
        )


class InvalidEmailVerificationLinkError(HttpMappedError):
    """Raised when an email verification link cannot be used.

    Mapped to HTTP 422 with the ``INVALID_EMAIL_VERIFICATION_LINK`` error code.
    A malformed or expired token, a deleted user, and an address changed since
    the link was mailed share one message: the remedy -- asking an admin for a
    new link -- is the same.
    """

    code = "INVALID_EMAIL_VERIFICATION_LINK"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__(
            "This verification link is invalid or has expired. "
            "Ask an admin to send a new one."
        )


class CaptchaFailedError(HttpMappedError):
    """Raised when a submitted CAPTCHA token is missing, invalid, or rejected.

    Mapped to HTTP 422 with the ``CAPTCHA_FAILED`` error code.
    """

    code = "CAPTCHA_FAILED"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("CAPTCHA verification failed. Please try again.")


class CaptchaUnavailableError(HttpMappedError):
    """Raised when the configured CAPTCHA provider cannot be reached or errors out.

    Mapped to HTTP 502 with the ``CAPTCHA_UNAVAILABLE`` error code. The public
    message is fixed and never quotes upstream responses or credentials; the
    internal ``detail`` is logged server-side via :meth:`log`.
    """

    code = "CAPTCHA_UNAVAILABLE"
    http_status = 502

    def __init__(self, detail: str) -> None:
        """Initialize the error with an internal diagnostic detail.

        Args:
            detail: Server-side diagnostic text; never contains tokens or keys.
        """
        self.detail = detail
        super().__init__(f"CAPTCHA verification unavailable: {detail}")

    def public_message(self) -> str:
        """Return the fixed client-facing message; the detail is only logged."""
        return (
            "CAPTCHA verification is temporarily unavailable. Please try again later."
        )

    def log(self) -> None:
        """Log the internal detail server-side."""
        logger.warning("CAPTCHA verification unavailable: %s", self.detail)


class InvalidCurrentPasswordError(HttpMappedError):
    """Raised when a password change is refused because the current password is wrong.

    Mapped to HTTP 422 with the ``INVALID_CURRENT_PASSWORD`` error code -- not
    401, since the session itself is fine and the client treats a 401 as a
    signed-out session. Raised by ``AuthService.change_password``; the failure
    also counts towards the account's sign-in lockout.
    """

    code = "INVALID_CURRENT_PASSWORD"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("The current password is incorrect.")


class InvalidTotpCodeError(HttpMappedError):
    """Raised when a sign-in's authenticator code is wrong or already used.

    Mapped to HTTP 422 with the ``INVALID_TOTP_CODE`` error code -- not 401,
    which the client reads as a lost session. Raised by
    ``AuthService.complete_totp_login``; the failure counts towards the
    account's sign-in lockout like a wrong password.
    """

    code = "INVALID_TOTP_CODE"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("The authentication code is incorrect.")


class PasswordUnchangedError(HttpMappedError):
    """Raised when a password change would keep the same password.

    Mapped to HTTP 422 with the ``PASSWORD_UNCHANGED`` error code. Raised by
    ``AuthService.change_password``, so a user made to replace an
    admin-chosen password cannot just submit it again.
    """

    code = "PASSWORD_UNCHANGED"
    http_status = 422

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("The new password must differ from the current one.")


class PasswordChangeRequiredError(HttpMappedError):
    """Raised when a user must change an admin-chosen password before anything else.

    Mapped to HTTP 403 with the ``PASSWORD_CHANGE_REQUIRED`` error code. Raised
    by ``dependencies.auth.require_password_changed`` for every resource API
    while ``User.must_change_password`` is set; the ``/auth`` routes stay open
    so the user can still change the password or sign out.
    """

    code = "PASSWORD_CHANGE_REQUIRED"
    http_status = 403

    def __init__(self) -> None:
        """Initialize the error with its fixed message."""
        super().__init__("You must change your password before continuing.")


class ForbiddenError(HttpMappedError):
    """Raised when an authenticated user is not allowed to perform an action.

    Mapped to HTTP 403 with the ``FORBIDDEN`` error code. Unlike
    :class:`UnauthorizedError` (no valid session), the caller is authenticated but
    lacks permission for the specific resource — for example resolving an approval
    they are not the designated approver of.
    """

    code = "FORBIDDEN"
    http_status = 403

    def __init__(self, message: str = "Operation not permitted") -> None:
        super().__init__(message)


class NotFoundError(RepositoryError):
    """Raised when a requested entity does not exist in the database."""

    code = "NOT_FOUND"
    http_status = 404

    def __init__(self, entity: str, id_: str) -> None:
        self.entity = entity
        self.id = id_
        super().__init__(f"{entity} {id_!r} not found")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"entity": self.entity, "id": self.id}


class ForeignKeyViolationError(RepositoryError):
    """Raised when a required related entity (foreign key) does not exist."""

    code = "FOREIGN_KEY_VIOLATION"
    http_status = 422

    def __init__(self, entity: str, id_: str) -> None:
        self.entity = entity
        self.id = id_
        super().__init__(f"{entity} {id_!r} not found")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"entity": self.entity, "id": self.id}


class ReferencedError(RepositoryError):
    """Raised when deleting an entity that is still referenced by other records."""

    code = "CONFLICT_REFERENCED"
    http_status = 409


class DataSchemaInUseError(RepositoryError):
    """Raised when a change to a data schema would disturb what uses it.

    Whatever collects data for a schema names its fields: a workflow's task
    templates, its latest published version, and the tasks of unfinished runs.
    Most changes underneath them would lose values or make an open form impossible
    to submit; :func:`models.data_schema.is_safe_change` tells which do not.
    """

    code = "DATA_SCHEMA_IN_USE"
    http_status = 409

    def __init__(self, schema_id: str) -> None:
        self.schema_id = schema_id
        super().__init__(
            "While a workflow or an unfinished run uses a data schema, its fields "
            "cannot be removed, get another key, type or origin, lose an option, or "
            "become required, and a new one must be optional and not a yes/no input"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"schemaId": self.schema_id}


class UniqueViolationError(RepositoryError):
    """Raised when creating or updating a record would violate a unique constraint.

    Carries the ``entity`` name, the offending unique ``field``, and the duplicate
    ``value`` so the HTTP layer can surface them in the error envelope's
    ``details`` block when returning HTTP 409.
    """

    code = "CONFLICT_UNIQUE"
    http_status = 409

    def __init__(self, entity: str, field: str, value: str) -> None:
        self.entity = entity
        self.field = field
        self.value = value
        super().__init__(f"{entity} with {field} {value!r} already exists")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"field": self.field, "value": self.value}


class McpConnectionError(HttpMappedError):
    """Raised when a registered MCP server cannot be reached, launched, or errors out.

    Carries the ``server`` (name, URL, or command line — already known to the
    caller) and a ``reason`` string. The HTTP layer logs ``reason`` server-side
    but never returns it to the client, since it echoes the raw caught
    exception text.
    """

    code = "MCP_UNREACHABLE"
    http_status = 502

    def __init__(self, server: str, reason: str) -> None:
        self.server = server
        self.reason = reason
        super().__init__(f"MCP server {server!r} unreachable: {reason}")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"server": self.server}

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return f"MCP server {self.server!r} unreachable"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning("MCP server %s unreachable: %s", self.server, self.reason)


class SkillCloneError(HttpMappedError):
    """Raised when an AgentSkill repository cannot be cloned or its directory resolved.

    Carries the ``skill_id`` and a ``reason`` string. The HTTP layer logs
    ``reason`` server-side but never returns it to the client, mirroring
    :class:`McpConnectionError`, since it can embed raw git/network failure
    text.
    """

    code = "SKILL_CLONE_FAILED"
    http_status = 502

    def __init__(self, skill_id: str, reason: str) -> None:
        self.skill_id = skill_id
        self.reason = reason
        super().__init__(f"failed to prepare skill {skill_id!r}: {reason}")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"skillId": self.skill_id}

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return f"Failed to prepare skill {self.skill_id!r}"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning("Skill %s clone failed: %s", self.skill_id, self.reason)


class SkillNotReadyError(RepositoryError):
    """Raised when an AgentSkill has no published revision to run against.

    A skill becomes usable only once its clone has published a revision
    directory and recorded the sha on ``AgentSkill.commit_sha``. Until then —
    while the registration clone is still running, or after it failed — running
    a workflow on it has nothing to load. Also raised when the revision a
    WorkflowExecution pinned is no longer on disk and the skill has no current
    revision to fall back on, which an admin fixes by pulling the skill again.

    Carries the ``skill_id`` so the HTTP layer can surface it in the error
    envelope's ``details`` block when returning HTTP 409.
    """

    code = "SKILL_NOT_READY"
    http_status = 409

    def __init__(self, skill_id: str) -> None:
        self.skill_id = skill_id
        super().__init__(
            f"AgentSkill {skill_id!r} has no published revision; pull it first"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"skillId": self.skill_id}


class LlmNotConfiguredError(RepositoryError):
    """Raised when a tenant whose admin sets its LLM has not set both halves.

    A tenant in :attr:`models.tenant.LlmMode.tenant_admin` mode runs only on its
    own model and API key, never on the platform's, so its agents cannot run
    until the admin enters both. Returned as HTTP 409, like
    :class:`SkillNotReadyError`: the request is fine, the tenant is not ready.
    """

    code = "LLM_NOT_CONFIGURED"
    http_status = 409

    def __init__(self) -> None:
        """Set the message, which says who can fix it and where."""
        # Also the reason a knowledge source shows when its job fails on it.
        super().__init__(
            "This tenant's LLM is not set up: an Admin must enter a model and "
            "an API key under Admin Settings"
        )


class WorkflowNotRunnableError(RepositoryError):
    """Raised when a Workflow cannot be executed or published in its current state.

    Executing requires a ``published`` or ``modified`` workflow — or, for a
    caller holding the ``developer`` or ``super_admin`` role, a ``draft``
    workflow — and publishing requires at least one task template plus a design
    that is not already published. A workflow still ``generating``, left in
    ``failed``, holding no task templates, already ``published`` with no changes to
    promote, or a ``draft`` run attempted by a plain ``requester`` has nothing
    runnable. Nor is a design executed whose task dependencies form a cycle or
    point at a missing template.

    Carries the ``workflow_id`` and a human-readable ``reason`` so the HTTP
    layer can surface them in the error envelope's ``details`` block when
    returning HTTP 409.
    """

    code = "WORKFLOW_NOT_RUNNABLE"
    http_status = 409

    def __init__(self, workflow_id: str, reason: str) -> None:
        self.workflow_id = workflow_id
        self.reason = reason
        super().__init__(f"Workflow {workflow_id!r} is not runnable: {reason}")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"workflowId": self.workflow_id, "reason": self.reason}


class ApprovalAlreadyResolvedError(RepositoryError):
    """Raised when a decision is submitted for an approval that already has one.

    A decision is final. This never mattered much while an approval was
    addressed to a single user -- only they could submit one, and the UI
    disables the controls once a decision lands -- but a group-addressed
    approval is genuinely raced: two members can open the same chat and both
    click Approve. Silently letting the second write win would overwrite the
    first decision and leave ``decided_by`` naming whoever clicked last, which
    is not who resolved the request.

    Only a *status* change is blocked. Editing the ``response`` comment of an
    already-decided approval stays allowed, which
    :class:`~models.approval.Approval` explicitly contemplates.

    Carries the ``approval_id`` and the ``status`` already recorded so the HTTP
    layer can surface both in the error envelope's ``details`` block when
    returning HTTP 409.
    """

    code = "APPROVAL_ALREADY_RESOLVED"
    http_status = 409

    def __init__(self, approval_id: str, status: str) -> None:
        self.approval_id = approval_id
        self.status = status
        super().__init__(f"Approval {approval_id!r} was already resolved as {status!r}")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"approvalId": self.approval_id, "status": self.status}


class ElicitationAlreadyAnsweredError(RepositoryError):
    """Raised when an answer arrives for a question that is no longer open.

    A question an MCP server asked mid-call is answered once: the waiting tool
    call reads the first answer and moves on. A second answer -- a double
    click, a second tab -- or one that arrives after the question expired has
    nothing left to affect, and saying so beats silently dropping it.

    Carries the ``elicitation_id`` and the ``status`` already recorded so the
    HTTP layer can surface both in the error envelope's ``details`` block when
    returning HTTP 409.
    """

    code = "ELICITATION_ALREADY_ANSWERED"
    http_status = 409

    def __init__(self, elicitation_id: str, status: str) -> None:
        self.elicitation_id = elicitation_id
        self.status = status
        super().__init__(
            f"Question {elicitation_id!r} is no longer open (status {status!r})"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"elicitationId": self.elicitation_id, "status": self.status}


class WorkflowNotModifiedError(RepositoryError):
    """Raised when a Workflow has no unpublished changes to discard.

    ``POST /workflows/{id}/discard-changes`` only makes sense for a workflow in
    the ``modified`` state — one that was published and then edited, so a
    published snapshot exists to restore. Any other status (including a
    ``published`` workflow that is already in sync) has nothing to discard.

    Carries the ``workflow_id`` so the HTTP layer can surface it in the error
    envelope's ``details`` block when returning HTTP 409.
    """

    code = "WORKFLOW_NOT_MODIFIED"
    http_status = 409

    def __init__(self, workflow_id: str) -> None:
        self.workflow_id = workflow_id
        super().__init__(f"Workflow {workflow_id!r} has no unpublished changes")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"workflowId": self.workflow_id}


class WorkflowNotDeactivatableError(RepositoryError):
    """Raised when a Workflow is not published/modified, so there is nothing to deactivate.

    ``POST /workflows/{id}/deactivate`` only makes sense for a workflow that is
    currently ``published`` or ``modified`` — returning it to ``draft`` revokes
    the ``requester`` role's execute access until it is published again. Any
    other status (``draft``, ``generating``, ``failed``) has nothing to
    deactivate.

    Carries the ``workflow_id`` so the HTTP layer can surface it in the error
    envelope's ``details`` block when returning HTTP 409.
    """

    code = "WORKFLOW_NOT_DEACTIVATABLE"
    http_status = 409

    def __init__(self, workflow_id: str) -> None:
        self.workflow_id = workflow_id
        super().__init__(f"Workflow {workflow_id!r} is not published")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"workflowId": self.workflow_id}


class WorkflowPromptNotGeneratableError(RepositoryError):
    """Raised when a Workflow's prompt cannot be generated in its current state.

    ``POST /workflows/{id}/generate-prompt`` summarizes the workflow's
    design conversation, so it needs that conversation to exist and to be
    settled: a workflow still ``generating`` has a design run in flight, and
    one without a design session (or with an empty one) has nothing to
    summarize.

    Carries the ``workflow_id`` and a human-readable ``reason`` so the HTTP
    layer can surface them in the error envelope's ``details`` block when
    returning HTTP 409.
    """

    code = "WORKFLOW_PROMPT_NOT_GENERATABLE"
    http_status = 409

    def __init__(self, workflow_id: str, reason: str) -> None:
        self.workflow_id = workflow_id
        self.reason = reason
        super().__init__(
            f"Workflow {workflow_id!r} has no prompt to generate: {reason}"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"workflowId": self.workflow_id, "reason": self.reason}


class SummarizationFailedError(RepositoryError):
    """Raised when the LLM call summarizing a design conversation fails.

    Unlike the background generation job — which records the failure on the
    workflow row and moves on — the on-demand
    ``POST /workflows/{id}/generate-prompt`` has nothing else to deliver,
    so the failure surfaces as HTTP 502.

    Carries the ``workflow_id`` and a ``reason``. The HTTP layer logs ``reason``
    server-side but never returns it to the client, since it echoes the raw
    caught exception text.
    """

    code = "SUMMARIZATION_FAILED"
    http_status = 502

    def __init__(self, workflow_id: str, reason: str) -> None:
        self.workflow_id = workflow_id
        self.reason = reason
        super().__init__(
            f"Failed to summarize the design conversation of workflow "
            f"{workflow_id!r}: {reason}"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"workflowId": self.workflow_id}

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return f"Failed to summarize the design conversation of workflow {self.workflow_id!r}"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning(
            "Failed to summarize the design conversation of workflow %s: %s",
            self.workflow_id,
            self.reason,
        )


class RegistryUnavailableError(HttpMappedError):
    """Raised when the official MCP registry cannot be reached or errors out.

    Carries a ``reason`` string. The HTTP layer logs ``reason`` server-side
    but never returns it to the client, since it echoes the raw caught
    exception text.
    """

    code = "REGISTRY_UNREACHABLE"
    http_status = 502

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"MCP registry unavailable: {reason}")

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return "MCP registry unavailable"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning("MCP registry unavailable: %s", self.reason)


class DependencyCycleError(RepositoryError):
    """Raised when adding WorkflowTask dependency edges would create a cycle.

    Carries the ``task_id`` whose new dependencies introduce the cycle and the
    offending ``depends_on_id`` (the edge endpoint that closes the loop), so the
    HTTP layer can surface them in the error envelope's ``details`` block when
    returning HTTP 409.
    """

    code = "DEPENDENCY_CYCLE"
    http_status = 409

    def __init__(self, task_id: str, depends_on_id: str) -> None:
        self.task_id = task_id
        self.depends_on_id = depends_on_id
        super().__init__(
            f"Dependency from task {task_id!r} on {depends_on_id!r} "
            "would create a cycle"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"taskId": self.task_id, "dependsOnId": self.depends_on_id}


class ReasonError(RepositoryError):
    """Base for a validation failure whose whole story is a human-readable ``reason``.

    The reason is both the message and the envelope's ``details`` block;
    subclasses only name the code (and status) the API reports it under.
    """

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"reason": self.reason}


class AgentSkillValidationError(ReasonError):
    """Raised when an AgentSkill write would send credentials unsafely, or touch the built-in skill.

    The credential rule spans ``repo_url`` and ``repo_auth_password``, and a
    PATCH may touch only one of them, so only the service can see the merged
    result. The built-in skill (``builtin``) cannot be updated, pulled or
    deleted at all.
    Carries a human-readable ``reason`` surfaced in the error envelope's
    ``details`` block when returning HTTP 422.
    """

    code = "INVALID_AGENT_SKILL"
    http_status = 422


class UserGroupValidationError(ReasonError):
    """Raised when a write would change the membership of an IdP-mapped user group.

    A group with an ``idp_group`` mirrors that identity-provider group: its
    membership belongs to the provider and is synced at SSO sign-in, so admins
    may not edit it by hand. Carries a human-readable ``reason`` surfaced in the
    error envelope's ``details`` block when returning HTTP 422.
    """

    code = "INVALID_USER_GROUP"
    http_status = 422


class AvatarValidationError(ReasonError):
    """Raised when an uploaded avatar image has an unsupported type or exceeds the size limit.

    Carries a human-readable ``reason`` so the HTTP layer can surface it in the
    error envelope's ``details`` block when returning HTTP 422.
    """

    code = "INVALID_AVATAR"
    http_status = 422


class SessionFileValidationError(ReasonError):
    """Raised when a file cannot be attached to a workflow session.

    Covers an unusable name (empty, or nothing left once path separators and
    control characters are stripped), an empty file, a file over
    ``Settings.session_file_max_bytes``, and a session already at
    ``Settings.session_files_max_total_bytes``. Carries a human-readable
    ``reason`` surfaced in the error envelope's ``details`` block when
    returning HTTP 422, mirroring :class:`AvatarValidationError`.
    """

    code = "INVALID_SESSION_FILE"
    http_status = 422


class KnowledgeSourceValidationError(ReasonError):
    """Raised when a document or URL cannot be registered as a knowledge source.

    Covers an empty or unusably named upload, a file type the extractor does
    not read, a file over ``Settings.knowledge_source_max_bytes``, and a
    request to re-ingest or remove a source whose deletion is already in
    flight. Carries a human-readable ``reason`` surfaced in the error
    envelope's ``details`` block when returning HTTP 422.
    """

    code = "INVALID_KNOWLEDGE_SOURCE"
    http_status = 422


class McpServerValidationError(ReasonError):
    """Raised when an MCPServer create/update would leave an invalid transport shape.

    ``MCPServerCreate`` enforces the shape at the request boundary, but a PATCH
    body alone cannot: the rule applies to the merged result of the stored
    record and the partial update, which only the service can compute. Carries
    a human-readable ``reason`` surfaced in the error envelope's ``details``
    block when returning HTTP 422.
    """

    code = "INVALID_MCP_SERVER"
    http_status = 422


class McpToolMockValidationError(ReasonError):
    """Raised when an MCPToolMock create/update would leave an invalid target.

    ``McpToolMockCreate`` enforces the rule at the request boundary, but a PATCH
    body alone cannot: whether the merged mock targets a registered server or a
    built-in tool depends on the stored record, which only the service can see.
    Carries a human-readable ``reason`` surfaced in the error envelope's
    ``details`` block when returning HTTP 422.
    """

    code = "INVALID_MCP_TOOL_MOCK"
    http_status = 422


class SecretValidationError(ReasonError):
    """Raised when a Secret create/update would leave an invalid per-type shape.

    ``SecretCreate`` enforces the shape at the request boundary, but a PATCH
    body alone cannot: the rule applies to the merged result of the stored
    record and the partial update, which only the service can compute. Carries
    a human-readable ``reason`` surfaced in the error envelope's ``details``
    block when returning HTTP 422.
    """

    code = "INVALID_SECRET"
    http_status = 422


class SystemSettingsValidationError(ReasonError):
    """Raised when a system-settings update would leave an unusable SMTP configuration.

    Enabling email delivery needs a relay host and a sender address, and a relay
    that requires a username needs a password to go with it. The rule applies to
    the merged result of the stored record and the partial update (mirrors
    :class:`SecretValidationError`), which only the service can compute. Carries
    a human-readable ``reason`` surfaced in the error envelope's ``details``
    block when returning HTTP 422.
    """

    code = "INVALID_SYSTEM_SETTINGS"
    http_status = 422


class TenantValidationError(ReasonError):
    """Raised when a tenant update would leave an unusable Vault connection.

    A Vault address needs an auth method and a credential to go with it, and
    the AppRole method also needs a role id. The rule applies to the merged
    result of the stored record and the partial update (mirrors
    :class:`SystemSettingsValidationError`), which only the service can compute.
    Carries a human-readable ``reason`` surfaced in the error envelope's
    ``details`` block when returning HTTP 422.
    """

    code = "INVALID_TENANT"
    http_status = 422


class EmailSendError(HttpMappedError):
    """Raised when a message could not be handed to the configured SMTP relay.

    Carries a ``reason`` string. The HTTP layer logs ``reason`` server-side but
    never returns it to the client, mirroring :class:`McpConnectionError`: the
    text echoes the raw ``smtplib`` failure, which can quote relay banners and
    the configured credentials' username back at the caller.

    ``permanent`` says whether retrying could ever help. Only
    :mod:`infrastructure.email_sender` sets it, because only there is the
    ``smtplib`` exception type still in hand; the email queue worker reads it to
    decide between scheduling another attempt and writing the message off. The
    HTTP layer ignores it — a caller who asked for a test send gets the same 502
    either way.
    """

    code = "EMAIL_SEND_FAILED"
    http_status = 502

    def __init__(self, reason: str, *, permanent: bool = False) -> None:
        self.reason = reason
        self.permanent = permanent
        super().__init__(f"failed to send email: {reason}")

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return "Failed to send the message through the configured SMTP server"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning("SMTP delivery failed: %s", self.reason)


class UserValidationError(ReasonError):
    """Raised when a User create/update would combine super_admin with a tenant.

    A super admin is platform-scoped by definition and must never carry a
    tenant_id. On a PATCH the rule applies to the merged result of the stored
    record and the partial update (mirrors :class:`SecretValidationError`),
    which only the service can compute. Carries a human-readable ``reason``
    surfaced in the error envelope's ``details`` block when returning HTTP 422.
    """

    code = "INVALID_USER"
    http_status = 422


class SecretResolutionError(HttpMappedError):
    """Raised when a ``${secret:NAME/KEY}`` reference cannot be resolved to a value.

    Covers a missing secret name, a ciphertext that cannot be decrypted, a
    Vault read failure, and a ``vault``-type secret with no Vault connection
    configured. Carries the ``secret_name`` (already known to the caller) and a
    ``reason`` string; the HTTP layer logs ``reason`` server-side but never
    returns it to the client, mirroring :class:`McpConnectionError`.
    """

    code = "SECRET_RESOLUTION_FAILED"
    http_status = 502

    def __init__(self, secret_name: str, reason: str) -> None:
        self.secret_name = secret_name
        self.reason = reason
        super().__init__(f"failed to resolve secret {secret_name!r}: {reason}")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"secret": self.secret_name}

    def public_message(self) -> str:
        """Return the fixed client-facing message; the reason is only logged."""
        return f"Failed to resolve secret {self.secret_name!r}"

    def log(self) -> None:
        """Log the raw reason server-side."""
        logger.warning("Secret %s resolution failed: %s", self.secret_name, self.reason)


class SessionRunInProgressError(RepositoryError):
    """Raised when an agent run is requested for a session already being run.

    Only one process may drive a given ADK session at a time (see
    ``infrastructure/locks.py``): a second concurrent run would reason over an
    in-memory session that the first run's appends have already left behind.
    Carries the ``thread_id`` so the HTTP layer can surface it in the error
    envelope's ``details`` block when returning HTTP 409.
    """

    code = "SESSION_RUN_IN_PROGRESS"
    http_status = 409

    def __init__(self, thread_id: str) -> None:
        self.thread_id = thread_id
        super().__init__(
            f"An agent run is already in progress for session {thread_id!r}"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"threadId": self.thread_id}


class SessionAwaitingApprovalError(RepositoryError):
    """Raised when a chat message is sent to a session paused on an approval.

    The turn that requested the approval is still open on that call, and the
    agent cannot take a new message until it is answered -- by the approver's
    decision, not by the chat. Carries the session id for the envelope's
    ``details`` block when returning HTTP 409.
    """

    code = "SESSION_AWAITING_APPROVAL"
    http_status = 409

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(f"Session {session_id!r} is waiting for an approval decision")

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"sessionId": self.session_id}


class SessionInputValidationError(ReasonError):
    """Raised when input sent to a workflow session cannot be run.

    Covers an empty message, a form answer for a call the session is not
    waiting on, and input for a branch session that has already finished.
    Carries a human-readable ``reason`` surfaced in the error envelope's
    ``details`` block when returning HTTP 422.
    """

    code = "INVALID_SESSION_INPUT"
    http_status = 422


class DataRecordValidationError(ReasonError):
    """Raised when a form's values do not fit the data schema they are collected for.

    Also raised when a task is completed before its data was submitted. Carries a
    human-readable ``reason`` surfaced in the error envelope's ``details``
    block when returning HTTP 422.
    """

    code = "INVALID_DATA_RECORD"
    http_status = 422


class OutboundEmailNotDeletableError(RepositoryError):
    """Raised when deleting an OutboundEmail row that is not in a terminal status.

    A ``pending``/``sending`` row may be actively claimed by the queue worker
    (see :mod:`repositories.outbound_email_queue`); only ``sent``/``failed``
    rows -- the terminal states -- may be deleted through the super_admin API.

    Carries the ``email_id`` and the ``status`` found so the HTTP layer can
    surface both in the error envelope's ``details`` block when returning
    HTTP 409.
    """

    code = "OUTBOUND_EMAIL_NOT_DELETABLE"
    http_status = 409

    def __init__(self, email_id: str, status: str) -> None:
        self.email_id = email_id
        self.status = status
        super().__init__(
            f"OutboundEmail {email_id!r} cannot be deleted while its status "
            f"is {status!r}; only 'sent' or 'failed' rows may be deleted"
        )

    def details(self) -> dict[str, Any]:
        """Return the envelope's ``details`` block."""
        return {"outboundEmailId": self.email_id, "status": self.status}


class QueryValidationError(ReasonError):
    """Raised when a sort or filter query parameter is malformed or references an unknown field.

    Carries a human-readable ``reason`` so the HTTP layer can surface it in the
    error envelope's ``details`` block when returning HTTP 400.
    """

    code = "INVALID_QUERY"
    http_status = 400
