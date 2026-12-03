"""Tests for app.auth.password — Argon2id hashing and minimum length."""

import pytest

from app.auth.password import MIN_LENGTH, hash_password, verify_password


def test_hash_and_verify_round_trip():
    pw = "correct-horse-battery-staple"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, pw) is True
    assert verify_password(hashed, pw + "x") is False


def test_rejects_short_password():
    with pytest.raises(ValueError, match=str(MIN_LENGTH)):
        hash_password("a" * (MIN_LENGTH - 1))


def test_verify_returns_false_on_corrupt_hash():
    assert verify_password("not-a-valid-hash", "any-password-1234") is False
