"""Tests for app.core.time — shared UTC datetime helpers."""

from datetime import datetime, timedelta, timezone

from app.core.time import to_utc_naive, utcnow_aware, utcnow_naive


def test_utcnow_naive_has_no_tzinfo():
    dt = utcnow_naive()
    assert isinstance(dt, datetime)
    assert dt.tzinfo is None


def test_utcnow_aware_is_utc():
    dt = utcnow_aware()
    assert isinstance(dt, datetime)
    assert dt.tzinfo == timezone.utc


def test_to_utc_naive_preserves_naive_datetime():
    naive = datetime(2026, 6, 1, 12, 30, 0)
    assert to_utc_naive(naive) == naive
    assert to_utc_naive(naive).tzinfo is None


def test_to_utc_naive_converts_utc_aware():
    aware = datetime(2026, 6, 1, 12, 30, 0, tzinfo=timezone.utc)
    result = to_utc_naive(aware)
    assert result == datetime(2026, 6, 1, 12, 30, 0)
    assert result.tzinfo is None


def test_to_utc_naive_converts_non_utc_offset():
    ist = timezone(timedelta(hours=5, minutes=30))
    aware = datetime(2026, 6, 1, 18, 0, 0, tzinfo=ist)
    result = to_utc_naive(aware)
    assert result == datetime(2026, 6, 1, 12, 30, 0)
    assert result.tzinfo is None

    pdt = timezone(timedelta(hours=-7))
    aware_west = datetime(2026, 6, 1, 5, 30, 0, tzinfo=pdt)
    assert to_utc_naive(aware_west) == datetime(2026, 6, 1, 12, 30, 0)
