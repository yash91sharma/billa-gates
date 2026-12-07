"""Shared UTC datetime helpers.

SQLAlchemy columns in this codebase use naive ``DateTime`` storing UTC values.
These helpers keep naive/aware conversions consistent across models, auth
sessions, rate limiters, and run records without using the deprecated
``datetime.utcnow()``.
"""

from datetime import datetime, timezone


def utcnow_aware() -> datetime:
    """Current UTC timestamp with ``tzinfo=timezone.utc``."""
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    """Current UTC timestamp without ``tzinfo`` for naive SQLAlchemy columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc_naive(dt: datetime) -> datetime:
    """Convert ``dt`` to a naive UTC datetime.

    Aware datetimes with a non-UTC offset are converted to UTC before stripping
    ``tzinfo``; already-naive datetimes are assumed to be UTC and returned as-is.
    """
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
