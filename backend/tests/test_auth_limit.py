"""Tests for app.auth.limit — login lockout, attempt serialization, window cap."""

from datetime import datetime, timedelta, timezone

from app.auth.limit import BLOCK_TIME, MAX_FAILURES, LoginLimit, WindowLimit


def test_login_limit_blocks_after_max_failures_and_unblocks_after_window():
    t = [datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)]
    limit = LoginLimit(now_fn=lambda: t[0])

    for _ in range(MAX_FAILURES - 1):
        limit.failure()
        assert limit.retry_after() is None

    limit.failure()
    retry = limit.retry_after()
    assert retry == int(BLOCK_TIME.total_seconds())

    t[0] += BLOCK_TIME + timedelta(seconds=1)
    assert limit.retry_after() is None


def test_login_limit_failure_resets_expired_block_without_prior_retry_after():
    t = [datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)]
    limit = LoginLimit(now_fn=lambda: t[0])

    for _ in range(MAX_FAILURES):
        limit.failure()
    assert limit.retry_after() == int(BLOCK_TIME.total_seconds())

    # Block expires, and a single new failure arrives without retry_after() first
    t[0] += BLOCK_TIME + timedelta(seconds=1)
    limit.failure()
    assert limit.retry_after() is None

    # Remaining MAX_FAILURES - 1 failures are still allowed before re-blocking
    for _ in range(MAX_FAILURES - 2):
        limit.failure()
        assert limit.retry_after() is None
    limit.failure()
    assert limit.retry_after() == int(BLOCK_TIME.total_seconds())


def test_login_limit_success_clears_failures_and_block():
    t = [datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)]
    limit = LoginLimit(now_fn=lambda: t[0])

    for _ in range(MAX_FAILURES):
        limit.failure()
    assert limit.retry_after() is not None

    limit.success()
    assert limit.retry_after() is None


def test_login_limit_serializes_concurrent_attempts():
    limit = LoginLimit()
    with limit.attempt() as first:
        assert first is True
        with limit.attempt() as second:
            assert second is False
    with limit.attempt() as third:
        assert third is True


def test_window_limit_caps_calls_and_slides():
    t = [datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)]
    win = WindowLimit(max_calls=2, window=timedelta(seconds=60), now_fn=lambda: t[0])

    assert win.take() is None
    assert win.take() is None
    retry = win.take()
    assert retry == 60

    t[0] += timedelta(seconds=61)
    assert win.take() is None
