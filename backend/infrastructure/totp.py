"""Time-based one-time passwords (RFC 6238) for two-factor sign-in.

Only the parameters every common authenticator app reads from an
``otpauth://`` URI -- Google Authenticator, Microsoft Authenticator, FreeOTP --
are used: HMAC-SHA1, six digits, a 30-second step.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

#: Seconds each code is valid for.
STEP_SECONDS = 30
#: Digits in a code.
DIGITS = 6
#: Steps either side of the current one still accepted, for clock drift.
DRIFT_STEPS = 1
#: The service name authenticator apps show above the account.
ISSUER = "A2Flow"


def generate_secret() -> str:
    """Return a new random 160-bit secret, base32-encoded without padding."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def provisioning_uri(secret: str, account: str) -> str:
    """Return the ``otpauth://`` URI an authenticator app scans as a QR code.

    Args:
        secret: The base32 secret.
        account: The label the app shows under :data:`ISSUER`, e.g. ``user@tenant``.
    """
    label = quote(f"{ISSUER}:{account}", safe=":@")
    query = urlencode({"secret": secret, "issuer": ISSUER})
    return f"otpauth://totp/{label}?{query}"


def code_at(secret: str, step: int) -> str:
    """Return the code for a time step (RFC 4226 HOTP over the step counter).

    Args:
        secret: The base32 secret.
        step: The time step, ``unix_time // STEP_SECONDS``.
    """
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def verify(
    secret: str, code: str, last_step: int | None, now: float | None = None
) -> int | None:
    """Check a submitted code, refusing one already used.

    Args:
        secret: The base32 secret.
        code: The code the user typed; spaces are ignored.
        last_step: The step of the last accepted code, or ``None``. That step
            and every earlier one are refused, so a code cannot be replayed.
        now: Unix time to check against; the current time when ``None``.

    Returns:
        The matching step, to store as the new ``last_step``, or ``None`` when
        the code is wrong or already used.
    """
    code = code.replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    current = int((time.time() if now is None else now) // STEP_SECONDS)
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None
