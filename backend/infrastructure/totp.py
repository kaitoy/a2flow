"""Time-based one-time passwords (RFC 6238) for two-factor sign-in.

Only the parameters every common authenticator app reads from an
``otpauth://`` URI -- Google Authenticator, Microsoft Authenticator, FreeOTP --
are used: HMAC-SHA1, six digits, a 30-second step.
"""

import base64
import binascii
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
#: Minimum decoded length (128 bits, RFC 4226 section 4) accepted for an
#: operator-supplied TOTP secret. :func:`generate_secret` generates 20 bytes
#: (160 bits).
MIN_SECRET_BYTES = 16


def generate_secret() -> str:
    """Return a new random 160-bit secret, base32-encoded without padding."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def normalize_secret(raw: str) -> str:
    """Validate and canonicalize an operator-supplied Base32 TOTP secret.

    Strips ASCII whitespace, hyphens, and trailing ``=`` padding, uppercases,
    verifies canonical Base32 encoding, and enforces at least
    :data:`MIN_SECRET_BYTES` bytes of key material (RFC 4226 section 4).
    Validation errors never echo ``raw``.

    Args:
        raw: The raw Base32 secret string (for example, from an environment
            variable or copied from an authenticator app).

    Returns:
        The canonical unpadded uppercase Base32 secret.

    Raises:
        ValueError: If ``raw`` is not valid canonical Base32 or decodes to
            fewer than :data:`MIN_SECRET_BYTES` bytes.
    """
    error = (
        f"TOTP secret must be a valid Base32 value encoding at least "
        f"{MIN_SECRET_BYTES} bytes"
    )
    if not raw.isascii():
        raise ValueError(error)
    cleaned = "".join(ch for ch in raw if ch not in " \t\r\n-").upper().rstrip("=")
    if not cleaned or "=" in cleaned:
        raise ValueError(error)
    padded = cleaned + "=" * (-len(cleaned) % 8)
    try:
        decoded = base64.b32decode(padded, casefold=False)
    except (ValueError, binascii.Error):
        raise ValueError(error) from None
    if len(decoded) < MIN_SECRET_BYTES:
        raise ValueError(error)
    canonical = base64.b32encode(decoded).decode().rstrip("=")
    if canonical != cleaned:
        raise ValueError(error)
    return canonical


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
