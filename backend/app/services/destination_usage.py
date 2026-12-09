"""Destination drive capacity measurement and TTL caching.

The sole `shutil.disk_usage` site in `app/` (pinned by AST test).
`free_bytes` comes from `f_bavail` (never `total - used`); `reserved_bytes`
reports the root-reserved gap. Unavailable drives are never cached.
"""

import asyncio
import os
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from time import monotonic as _monotonic

from app.core import fs
from app.core.logging import get_logger, log_call
from app.core.time import utcnow_naive

logger = get_logger(__name__)

DESTINATIONS_ROOT: str = "/destinations"
_DEFAULT_TTL_SECONDS: int = 300

SentinelCheck = Callable[[str], bool]


@dataclass(frozen=True)
class Measurement:
    """One destination's capacity snapshot (frozen so cached rows stay immutable)."""

    label: str
    path: str
    available: bool
    unavailable_reason: str | None
    total_bytes: int | None
    used_bytes: int | None
    free_bytes: int | None
    reserved_bytes: int | None
    percent_used: float | None
    filesystem_id: str | None
    is_separate_mount: bool | None
    sentinel_present: bool | None
    shares_filesystem_with: tuple[str, ...]
    measured_at: datetime


_cache: dict[str, tuple[Measurement, float]] = {}


def _clear_cache() -> None:
    _cache.clear()


@log_call
def invalidate(label: str | None = None) -> None:
    """Drop cached capacity for `label` (or all labels). Never raises."""
    if label is None:
        _cache.clear()
        return
    _cache.pop(label, None)


def _unavailable(label: str, path: str, reason: str) -> Measurement:
    return Measurement(
        label=label,
        path=path,
        available=False,
        unavailable_reason=reason,
        total_bytes=None,
        used_bytes=None,
        free_bytes=None,
        reserved_bytes=None,
        percent_used=None,
        filesystem_id=None,
        is_separate_mount=None,
        sentinel_present=None,
        shares_filesystem_with=(),
        measured_at=utcnow_naive(),
    )


def build_destination_path(label: str) -> str:
    return os.path.join(DESTINATIONS_ROOT, label)


def _device_id(path: str) -> str | None:
    try:
        st_dev = os.stat(path).st_dev
    except OSError:
        return None
    return f"{os.major(st_dev)}:{os.minor(st_dev)}"


_UNSET_ROOT_ID = object()


def _measure_label(
    label: str,
    sentinel_check: SentinelCheck | None,
    root_device_id: str | None | object = _UNSET_ROOT_ID,
) -> Measurement:
    """Read one destination's capacity in a single bounded worker-thread hop."""
    path = build_destination_path(label)
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        logger.warning("destination usage unreadable label=%s error=%r", label, exc)
        return _unavailable(label, path, str(exc))

    total, used, free = usage.total, usage.used, usage.free
    reserved = max(0, total - used - free)
    percent_used = round(used / total * 100, 1) if total > 0 else None

    filesystem_id = _device_id(path)
    root_id = (
        _device_id(DESTINATIONS_ROOT)
        if root_device_id is _UNSET_ROOT_ID
        else root_device_id
    )
    is_separate_mount = (
        None if filesystem_id is None or root_id is None else filesystem_id != root_id
    )

    sentinel_present: bool | None = None
    if sentinel_check is not None:
        try:
            sentinel_present = bool(sentinel_check(label))
        except OSError as exc:
            logger.warning("sentinel check failed label=%s error=%r", label, exc)

    return Measurement(
        label=label,
        path=path,
        available=True,
        unavailable_reason=None,
        total_bytes=total,
        used_bytes=used,
        free_bytes=free,
        reserved_bytes=reserved,
        percent_used=percent_used,
        filesystem_id=filesystem_id,
        is_separate_mount=is_separate_mount,
        sentinel_present=sentinel_present,
        shares_filesystem_with=(),
        measured_at=utcnow_naive(),
    )


@log_call
async def measure(
    label: str,
    *,
    sentinel_check: SentinelCheck | None = None,
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    use_cache: bool = True,
    _root_device_id: str | None | object = _UNSET_ROOT_ID,
) -> Measurement:
    """Measure one destination, serving a cached reading within `ttl_seconds`."""
    now = _monotonic()
    if use_cache:
        cached = _cache.get(label)
        if cached is not None and cached[1] > now:
            return cached[0]

    path = build_destination_path(label)
    timeout_reason = (
        f"{path} did not respond within "
        f"{fs.FS_PROBE_TIMEOUT_SECONDS}s — the mount may be detached or hung"
    )
    measurement = await fs.run_probe(
        _measure_label,
        label,
        sentinel_check,
        _root_device_id,
        default=_unavailable(label, path, timeout_reason),
    )

    if measurement.available:
        _cache[label] = (measurement, now + ttl_seconds)

    return measurement


@log_call
async def list_usage(
    labels: Iterable[str],
    *,
    sentinel_check: SentinelCheck | None = None,
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    use_cache: bool = True,
) -> list[Measurement]:
    """Measure all labels concurrently (sorted by label) and tag shared devices."""
    ordered = sorted(labels)
    if not ordered:
        return []
    root_device_id = await fs.run_probe(_device_id, DESTINATIONS_ROOT, default=None)
    rows: list[Measurement] = list(
        await asyncio.gather(
            *(
                measure(
                    label,
                    sentinel_check=sentinel_check,
                    ttl_seconds=ttl_seconds,
                    use_cache=use_cache,
                    _root_device_id=root_device_id,
                )
                for label in ordered
            )
        )
    )

    by_device: dict[str, list[str]] = {}
    for row in rows:
        if row.filesystem_id is not None:
            by_device.setdefault(row.filesystem_id, []).append(row.label)

    return [
        replace(
            row,
            shares_filesystem_with=tuple(
                sibling
                for sibling in by_device.get(row.filesystem_id or "", [])
                if sibling != row.label
            ),
        )
        for row in rows
    ]


__all__ = [
    "Measurement",
    "build_destination_path",
    "invalidate",
    "list_usage",
    "measure",
]
