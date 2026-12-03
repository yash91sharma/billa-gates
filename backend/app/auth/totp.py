"""TOTP (RFC 6238): 30s step, 6 digits, +-1 step window with replay protection."""

import hmac
import io
from datetime import datetime, timedelta, timezone

import pyotp
import segno
from pyotp.totp import TOTP

ISSUER = "Billa-Gates"
STEP = timedelta(seconds=30)
DIGITS = 6


def new_secret() -> str:
    """Generate a new random base32 TOTP secret (160 bits)."""
    return pyotp.random_base32()


def provisioning_uri(secret: str, name: str = "admin") -> str:
    """Build the otpauth:// URI for authenticator apps."""
    totp = TOTP(secret)
    return totp.provisioning_uri(name=name, issuer_name=ISSUER)


def verify(
    secret: str,
    code: str,
    last_step: int | None,
    *,
    now: datetime | None = None,
) -> int | None:
    """Return the matched TOTP step or None on failure / replay."""
    cleaned = code.replace(" ", "")
    if len(cleaned) != DIGITS or not (cleaned.isascii() and cleaned.isdigit()):
        return None
    current = now if now is not None else datetime.now(timezone.utc)
    totp = TOTP(secret)
    step_seconds = int(STEP.total_seconds())
    now_step = int(current.timestamp()) // step_seconds
    for step in (now_step - 1, now_step, now_step + 1):
        if last_step is not None and step <= last_step:
            continue
        expected = totp.at(step * step_seconds)
        if hmac.compare_digest(expected, cleaned):
            return step
    return None


def qr_svg(uri: str) -> str:
    """Render `uri` as a namespaced SVG document suitable for `<img src='data:...'>`."""
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(
        buffer, kind="svg", scale=5, border=2, xmldecl=False, nl=False
    )
    return buffer.getvalue().decode()
