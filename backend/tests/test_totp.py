"""Tests for app.auth.totp — RFC 6238 TOTP generation, replay protection, QR SVG."""

from datetime import datetime, timezone

from pyotp.totp import TOTP

from app.auth.totp import ISSUER, new_secret, provisioning_uri, qr_svg, verify


def test_new_secret_and_provisioning_uri():
    secret = new_secret()
    assert len(secret) == 32
    uri = provisioning_uri(secret)
    assert uri.startswith("otpauth://totp/")
    assert f"issuer={ISSUER}" in uri or "issuer=Billa-Gates" in uri
    assert secret in uri


def test_verify_accepts_current_and_adjacent_steps_and_blocks_replay():
    secret = new_secret()
    now = datetime(2026, 6, 1, 12, 0, 15, tzinfo=timezone.utc)
    now_step = int(now.timestamp()) // 30
    totp = TOTP(secret)

    # Current step works
    code = totp.at(now_step * 30)
    matched = verify(secret, code, last_step=None, now=now)
    assert matched == now_step

    # Replay of same or older step is rejected
    assert verify(secret, code, last_step=now_step, now=now) is None
    prev_code = totp.at((now_step - 1) * 30)
    assert verify(secret, prev_code, last_step=now_step, now=now) is None

    # Next step within +1 window succeeds even with last_step=now_step
    next_code = totp.at((now_step + 1) * 30)
    assert verify(secret, next_code, last_step=now_step, now=now) == now_step + 1


def test_verify_strips_spaces_and_rejects_bad_codes():
    secret = new_secret()
    now = datetime(2026, 6, 1, 12, 0, 15, tzinfo=timezone.utc)
    code = TOTP(secret).at(int(now.timestamp()))
    spaced = f"{code[:3]} {code[3:]}"
    assert verify(secret, spaced, last_step=None, now=now) is not None
    assert verify(secret, "12345", last_step=None, now=now) is None
    assert verify(secret, "abcdef", last_step=None, now=now) is None
    assert verify(secret, "1234567", last_step=None, now=now) is None


def test_qr_svg_contains_svg_namespace():
    svg = qr_svg(provisioning_uri(new_secret()))
    assert "<svg" in svg
    assert 'xmlns="http://www.w3.org/2000/svg"' in svg
