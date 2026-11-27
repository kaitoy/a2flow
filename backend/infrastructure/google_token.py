"""Google OAuth 2.0 access tokens for MCP servers, minted from a stored credential.

Google-managed remote MCP servers (``https://container.googleapis.com/mcp``
and its siblings) do not take API keys: every request must carry
``Authorization: Bearer <OAuth 2.0 access token>`` minted for a Google Cloud
identity -- a service account, or a user who granted consent once. An access
token lives an hour, so one cannot simply be pasted into a Secret. What is
stored instead is the *credential that mints them*, and this module turns
that credential into a fresh token at connection time --
:meth:`infrastructure.secret_resolver.SecretResolver.resolve_text` calls
:func:`mint_token` for every ``${gcp-token:NAME/KEY}`` placeholder.

Two credential JSON shapes are accepted, told apart by their ``type``:

* ``service_account`` -- a service account key as downloaded from the Cloud
  Console. Tokens are minted with the ``cloud-platform`` scope, which every
  Google Cloud MCP server accepts.
* ``authorized_user`` -- what ``gcloud auth application-default login
  --client-id-file=<OAuth client JSON> --scopes=...`` writes to
  ``application_default_credentials.json``: the OAuth client id and secret
  plus the refresh token that consent produced. Tokens carry whatever scopes
  were granted then, so none are requested here.

Either way the token endpoint is Google's, never the one the JSON names:
google-auth already ignores an ``authorized_user`` ``token_uri``, and
:func:`_load_credentials` overrides a service account's, so a stored
credential cannot point the backend's POST at an internal address.

Anything else -- another ``type``, malformed JSON, a refresh the token
endpoint rejects -- surfaces as
:class:`repositories.exceptions.SecretResolutionError`, the same 502 a
dangling ``${secret:...}`` reference produces, with the raw reason logged
server-side only.

Lives beside :mod:`infrastructure.mcp_connection` rather than in
:mod:`infrastructure.mcp_client` for the same reason secret resolution does:
the token is minted here, in the backend, and crosses to the MCP proxy as an
already-resolved header value, so that container needs no Google credential.
"""

import asyncio
import json
from functools import lru_cache

from google.auth.credentials import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import credentials as user_credentials
from google.oauth2 import service_account

from repositories.exceptions import SecretResolutionError

#: Scope a service account token is minted with. Broad on purpose: it is what
#: every Google Cloud MCP server accepts, and the identity's IAM roles -- not
#: the scope -- are what actually bound what its tools may do.
_SERVICE_ACCOUNT_SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)

#: Google's OAuth 2.0 token endpoint -- the only one a token is minted at.
_GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


@lru_cache(maxsize=16)
def _load_credentials(info_json: str) -> Credentials:
    """Parse a credential JSON into the google-auth object that mints tokens.

    Cached on the JSON text itself so the access token google-auth keeps on
    the object survives across connections: one refresh an hour per distinct
    credential, not one per tool call.

    Args:
        info_json: The stored credential, as JSON text.

    Returns:
        Scoped service account credentials whose ``token_uri`` is always
        Google's, or authorized-user credentials carrying the scopes consent
        granted.

    Raises:
        ValueError: If the text is not a JSON object, its ``type`` is neither
            ``service_account`` nor ``authorized_user``, or it lacks a field
            that type requires.
    """
    info = json.loads(info_json)
    if not isinstance(info, dict):
        raise ValueError("credential JSON must be an object")
    kind = info.get("type")
    if kind == "service_account":
        return service_account.Credentials.from_service_account_info(  # type: ignore[no-any-return,no-untyped-call]
            {**info, "token_uri": _GOOGLE_TOKEN_URI}, scopes=_SERVICE_ACCOUNT_SCOPES
        )
    if kind == "authorized_user":
        return user_credentials.Credentials.from_authorized_user_info(info)  # type: ignore[no-any-return,no-untyped-call]
    raise ValueError(f"unsupported credential type: {kind!r}")


def _access_token(info_json: str) -> str:
    """Return a currently valid access token for the credential, refreshing if stale.

    Runs blocking I/O (the token endpoint round-trip) and so is called through
    :func:`asyncio.to_thread`.

    Args:
        info_json: The stored credential, as JSON text.

    Returns:
        The bearer token.

    Raises:
        ValueError: See :func:`_load_credentials`.
        google.auth.exceptions.GoogleAuthError: If the token endpoint rejects
            the refresh.
    """
    # ponytail: no lock around refresh -- two calls racing on an expired
    # token both refresh, harmlessly. Add a per-credential lock if the token
    # endpoint's quota ever shows up in the logs.
    credentials = _load_credentials(info_json)
    if not credentials.valid:
        credentials.refresh(Request())  # type: ignore[no-untyped-call]
    return str(credentials.token)


async def mint_token(secret_name: str, info_json: str) -> str:
    """Return an access token minted from a stored credential.

    Args:
        secret_name: The secret the credential came from, named in any error.
        info_json: The credential JSON read from that secret's entry.

    Returns:
        The bearer token.

    Raises:
        SecretResolutionError: If the credential is malformed or the token
            endpoint rejects the refresh.
    """
    try:
        return await asyncio.to_thread(_access_token, info_json)
    except (ValueError, GoogleAuthError) as e:
        raise SecretResolutionError(secret_name, str(e)) from e
