"""Tests for ``app/core/config.py``.

The module had 0% coverage — no test imported it. It is small, but it carries
the timezone the whole deployment runs in: the README's recommended `TZ` env
var is what makes restic stamp snapshots with a local offset, what schedule
triggers are evaluated against, and what run timestamps mean. A `Settings`
that silently ignored `TZ` would move every scheduled backup by hours.
"""

import importlib

import pytest

import app.core.config as config_module
from app.core.config import Settings


def test_tz_defaults_to_utc(monkeypatch):
    """With nothing in the environment, the app runs on UTC."""
    monkeypatch.delenv("TZ", raising=False)

    assert Settings(_env_file=None).tz == "UTC"


@pytest.mark.parametrize(
    "value",
    ["America/Los_Angeles", "Europe/London", "Asia/Kolkata", "UTC"],
)
def test_tz_is_read_from_the_environment(monkeypatch, value):
    """`TZ` is the documented deployment knob; it has to actually land."""
    monkeypatch.setenv("TZ", value)

    assert Settings(_env_file=None).tz == value


def test_tz_env_var_is_matched_case_insensitively(monkeypatch):
    """The field is `tz` but the environment variable everyone sets is `TZ`.

    pydantic-settings matches case-insensitively by default; this pins that,
    because a switch to `case_sensitive = True` would leave the field on its
    UTC default while `TZ` looks correctly set in the container.
    """
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setenv("TZ", "Australia/Sydney")

    assert Settings(_env_file=None).tz == "Australia/Sydney"


def test_unrelated_environment_variables_are_ignored(monkeypatch):
    """`extra = "ignore"` — the process environment is full of unrelated names.

    Without it, any env var in the container would raise a ValidationError at
    import time and the app would not boot.
    """
    monkeypatch.setenv("SOME_UNRELATED_VARIABLE", "x")
    monkeypatch.setenv("RESTIC_PASSWORD", "not-a-setting")

    settings = Settings(_env_file=None)

    assert settings.tz
    assert not hasattr(settings, "some_unrelated_variable")


def test_module_exposes_an_importable_singleton():
    """Callers do `from app.core.config import settings`, not `Settings()`."""
    assert isinstance(config_module.settings, Settings)
    assert isinstance(config_module.settings.tz, str)


def test_the_module_imports_cleanly_with_a_populated_environment(monkeypatch):
    """Import must not raise — it happens at app startup, before any handler."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    reloaded = importlib.reload(config_module)

    assert reloaded.settings.tz == "Europe/Berlin"

    # Leave the module as the rest of the session found it.
    monkeypatch.undo()
    importlib.reload(config_module)


# ── BG_SECRET_KEY & _FILE secret loading ─────────────────────────────────────


def test_secret_key_defaults_to_none(monkeypatch):
    monkeypatch.delenv("BG_SECRET_KEY", raising=False)
    monkeypatch.delenv("BG_SECRET_KEY_FILE", raising=False)

    assert Settings(_env_file=None).bg_secret_key is None


def test_secret_key_accepts_32_plus_chars(monkeypatch):
    monkeypatch.delenv("BG_SECRET_KEY_FILE", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY", "k" * 32)

    s = Settings(_env_file=None)
    assert s.bg_secret_key is not None
    assert s.bg_secret_key.get_secret_value() == "k" * 32


def test_secret_key_strips_whitespace_and_treats_blank_as_none(monkeypatch):
    monkeypatch.delenv("BG_SECRET_KEY_FILE", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY", "   \t\n  ")

    assert Settings(_env_file=None).bg_secret_key is None


def test_secret_key_rejects_short_value(monkeypatch):
    from pydantic import ValidationError

    monkeypatch.delenv("BG_SECRET_KEY_FILE", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY", "short-key")

    with pytest.raises(ValidationError, match="32"):
        Settings(_env_file=None)


def test_secret_key_reads_from_file(monkeypatch, tmp_path):
    secret_file = tmp_path / "secret_key"
    secret_file.write_text("  " + ("a" * 40) + "\n")
    monkeypatch.delenv("BG_SECRET_KEY", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY_FILE", str(secret_file))

    s = Settings(_env_file=None)
    assert s.bg_secret_key is not None
    assert s.bg_secret_key.get_secret_value() == "a" * 40


def test_secret_key_file_rejects_empty_file(monkeypatch, tmp_path):
    secret_file = tmp_path / "empty_key"
    secret_file.write_text("   \n")
    monkeypatch.delenv("BG_SECRET_KEY", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY_FILE", str(secret_file))

    with pytest.raises(ValueError, match="empty"):
        Settings(_env_file=None)


def test_secret_key_file_rejects_missing_file(monkeypatch, tmp_path):
    monkeypatch.delenv("BG_SECRET_KEY", raising=False)
    monkeypatch.setenv("BG_SECRET_KEY_FILE", str(tmp_path / "does_not_exist"))

    with pytest.raises(ValueError, match="Cannot read"):
        Settings(_env_file=None)


def test_secret_key_rejects_both_env_and_file(monkeypatch, tmp_path):
    secret_file = tmp_path / "secret_key"
    secret_file.write_text("b" * 40)
    monkeypatch.setenv("BG_SECRET_KEY", "a" * 40)
    monkeypatch.setenv("BG_SECRET_KEY_FILE", str(secret_file))

    with pytest.raises(ValueError, match="not both"):
        Settings(_env_file=None)
