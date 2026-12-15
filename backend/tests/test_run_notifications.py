"""Tests for app/services/run_notifications.py — settings snapshot + Web Push."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import AppSettings
from app.services.push import PushMessage
from app.services.run_notifications import RunNotifier, RunSettings

ALL_EVENTS_ON = dict(
    notify_on_start=True,
    notify_on_success=True,
    notify_on_failure=True,
    notify_on_warning=True,
    notify_on_verification=True,
)


@pytest.fixture
def factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


async def _seed_settings(factory, **overrides) -> None:
    async with factory() as s:
        s.add(AppSettings(id=1, **overrides))
        await s.commit()


def _notifier(**overrides) -> tuple[RunNotifier, AsyncMock]:
    run_path = overrides.pop("run_path", "/runs/r1")
    settings = RunSettings(**{**ALL_EVENTS_ON, **overrides})
    sender = AsyncMock(return_value="sent")
    fake_factory = MagicMock()
    return (
        RunNotifier(settings, "Photos", factory=fake_factory, run_path=run_path),
        sender,
    )


async def test_load_reads_the_settings_row(factory):
    await _seed_settings(
        factory,
        notify_on_start=False,
        default_job_timeout_hours=6,
        auto_unlock=False,
        metadata_timeout_seconds=90,
    )

    settings = await RunSettings.load(factory)

    assert settings.notify_on_start is False
    assert settings.default_job_timeout_hours == 6
    assert settings.auto_unlock is False
    assert settings.metadata_timeout_seconds == 90


async def test_load_without_a_settings_row_uses_the_rows_own_defaults(factory):
    """No row and a freshly created row must mean the same settings.

    The fallback once had its own defaults — every alert off — while a new
    ``AppSettings`` row has every alert on, so the answer to "does a failed
    run push?" depended on which of the two a run happened to read.
    """
    without_row = await RunSettings.load(factory)

    await _seed_settings(factory)
    with_fresh_row = await RunSettings.load(factory)

    assert without_row == with_fresh_row
    assert without_row.notify_on_failure is True


def test_bare_run_settings_match_a_fresh_settings_row():
    """``RunSettings()`` is the shipped defaults, not a second opinion on them."""
    columns = AppSettings.__table__.c
    for field in (
        "notify_on_start",
        "notify_on_success",
        "notify_on_failure",
        "notify_on_warning",
        "notify_on_verification",
        "default_job_timeout_hours",
        "auto_unlock",
        "metadata_timeout_seconds",
    ):
        assert getattr(RunSettings(), field) == columns[field].default.arg, field


async def test_no_push_without_factory():
    settings = RunSettings(**ALL_EVENTS_ON)
    notifier = RunNotifier(settings, "Photos", factory=None)
    sender = AsyncMock()
    with patch("app.services.run_notifications.send_all", sender):
        await notifier.failed("boom")
    sender.assert_not_called()


@pytest.mark.parametrize(
    "flag,call",
    (
        ("notify_on_start", lambda n: n.backup_started("documents", "main")),
        ("notify_on_success", lambda n: n.backup_succeeded(12, 3)),
        ("notify_on_warning", lambda n: n.backup_warned(12, ["something"])),
        ("notify_on_failure", lambda n: n.failed("boom")),
        ("notify_on_warning", lambda n: n.canceled(12, kind_label="Backup")),
        ("notify_on_verification", lambda n: n.verification_started("structural")),
        ("notify_on_verification", lambda n: n.verification_finished(passed=True)),
    ),
)
async def test_each_event_is_gated_on_its_own_flag(flag, call):
    notifier, sender = _notifier(**{flag: False})

    with patch("app.services.run_notifications.send_all", sender):
        await call(notifier)

    sender.assert_not_called()


async def test_the_other_flags_do_not_gate_an_event():
    notifier, sender = _notifier(
        notify_on_start=False, notify_on_success=False, notify_on_warning=False
    )

    with patch("app.services.run_notifications.send_all", sender):
        await notifier.failed("boom")

    sender.assert_called_once()


async def _sent(coro_factory, **overrides) -> PushMessage:
    notifier, sender = _notifier(**overrides)
    with patch("app.services.run_notifications.send_all", sender):
        await coro_factory(notifier)
    sender.assert_called_once()
    return sender.call_args.args[0]


@pytest.mark.parametrize(
    "call,title,priority",
    (
        (
            lambda n: n.backup_started("documents", "main"),
            "Starting backup: Photos",
            "default",
        ),
        (
            lambda n: n.backup_succeeded(12, 3),
            "Backup succeeded: Photos",
            "default",
        ),
        (
            lambda n: n.backup_warned(12, ["nope"]),
            "Backup completed with warnings: Photos",
            "high",
        ),
        (lambda n: n.failed("boom"), "Backup failed: Photos", "high"),
        (
            lambda n: n.failed("boom", kind_label="Prune"),
            "Prune failed: Photos",
            "high",
        ),
        (
            lambda n: n.canceled(12, kind_label="Backup"),
            "Backup canceled: Photos",
            "high",
        ),
        (
            lambda n: n.canceled(12, kind_label="Verification"),
            "Verification canceled: Photos",
            "high",
        ),
        (
            lambda n: n.verification_started("full"),
            "Verification started: Photos",
            "default",
        ),
        (
            lambda n: n.verification_finished(passed=True),
            "Verification passed: Photos",
            "default",
        ),
        (
            lambda n: n.verification_finished(passed=False),
            "Verification failed: Photos",
            "high",
        ),
    ),
)
async def test_titles_and_priority_name_the_job_and_outcome(call, title, priority):
    msg = await _sent(call, run_path="/runs/abc")
    assert msg.title == title
    assert msg.priority == priority
    assert msg.path == "/runs/abc"


async def test_warning_body_lists_every_reason_that_applied():
    msg = await _sent(
        lambda n: n.backup_warned(
            90, ["some files could not be read", "retention failed"]
        )
    )
    assert "some files could not be read" in msg.body
    assert "retention failed" in msg.body
    assert "90" in msg.body


async def test_failure_body_is_truncated_to_a_push_sized_excerpt():
    msg = await _sent(lambda n: n.failed("x" * 5000))
    assert len(msg.body) == 200


async def test_failure_body_falls_back_when_there_is_no_message():
    msg = await _sent(lambda n: n.failed(""))
    assert msg.body == "Unknown error"


async def test_failure_body_fallback_can_name_the_step():
    msg = await _sent(
        lambda n: n.failed("", fallback="Unknown error during init check")
    )
    assert msg.body == "Unknown error during init check"


async def test_a_broken_push_relay_cannot_fail_a_run():
    notifier, _ = _notifier()
    exploding = AsyncMock(side_effect=RuntimeError("connection refused"))

    with patch("app.services.run_notifications.send_all", exploding):
        await notifier.failed("boom")

    exploding.assert_called_once()


async def test_a_broken_push_relay_is_logged(caplog):
    notifier, _ = _notifier()
    exploding = AsyncMock(side_effect=RuntimeError("connection refused"))

    with patch("app.services.run_notifications.send_all", exploding):
        await notifier.backup_succeeded(1, 1)

    assert "send_all failed" in caplog.text


async def test_settings_are_frozen():
    settings = RunSettings(**ALL_EVENTS_ON)
    with pytest.raises(Exception):
        settings.notify_on_failure = False  # type: ignore[misc]


async def test_notifier_is_built_from_settings_for_one_job():
    settings = RunSettings(**ALL_EVENTS_ON)
    notifier = settings.notifier("Documents", factory=MagicMock(), run_path="/runs/1")
    sender = AsyncMock(return_value="sent")

    with patch("app.services.run_notifications.send_all", sender):
        await notifier.failed("boom")

    assert sender.call_args.args[0].title == "Backup failed: Documents"


async def test_uuid_job_names_are_not_special_cased():
    name = str(uuid.uuid4())
    settings = RunSettings(**ALL_EVENTS_ON)
    sender = AsyncMock(return_value="sent")

    with patch("app.services.run_notifications.send_all", sender):
        await settings.notifier(name, factory=MagicMock()).failed("boom")

    assert name in sender.call_args.args[0].title
