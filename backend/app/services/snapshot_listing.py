"""On-demand snapshot listing with a short TTL cache (restic is source of truth)."""

import json
from time import monotonic as _monotonic
from typing import Any

from app.core.logging import get_logger, log_call
from app.services import restic, restic_process

logger = get_logger(__name__)

_DEFAULT_TIMEOUT_SECONDS = 60
_DEFAULT_TTL_SECONDS = 30


class SnapshotListingError(Exception):
    """Raised when restic snapshots cannot be listed for any reason."""


_cache: dict[str, tuple[list[dict[str, Any]], float]] = {}


def invalidate(repo_path: str | None = None) -> None:
    """Drop cached snapshots for `repo_path`, or all repos when None."""
    if repo_path is None:
        _cache.clear()
        return
    _cache.pop(repo_path, None)


def _clear_cache() -> None:
    invalidate(None)


def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Map restic's snapshot JSON to the API response shape."""
    summary = raw.get("summary")
    size_bytes = (
        summary.get("total_bytes_processed") if isinstance(summary, dict) else None
    )
    return {
        "snapshot_id": raw.get("id"),
        "snapshot_time": raw.get("time"),
        "hostname": raw.get("hostname") or "",
        "paths": raw.get("paths") or [],
        "tags": raw.get("tags"),
        "size_bytes": size_bytes,
    }


@log_call
async def list_snapshots(
    repo_path: str,
    password: str,
    *,
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS,
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """Query `restic snapshots --json --no-lock` with optional TTL caching.

    Errors are never cached; every failure raises `SnapshotListingError`.
    """
    now = _monotonic()
    if use_cache:
        cached = _cache.get(repo_path)
        if cached is not None and cached[1] > now:
            return [dict(item) for item in cached[0]]

    outcome = await restic_process.run_restic(
        restic.build_snapshots_args(),
        env_overrides=restic.build_restic_env_overrides(repo_path, password),
        timeout_seconds=timeout_seconds,
    )
    if outcome.timed_out:
        raise SnapshotListingError(
            f"restic snapshots timed out after {timeout_seconds}s"
        ) from outcome.error
    if outcome.error is not None:
        raise SnapshotListingError(
            f"failed to launch restic: {outcome.error}"
        ) from outcome.error
    if outcome.returncode != 0:
        raise SnapshotListingError(
            f"restic snapshots failed rc={outcome.returncode} "
            f"stderr={outcome.stderr.decode()!r}"
        )

    try:
        raw = json.loads(outcome.stdout.decode())
    except json.JSONDecodeError as exc:
        raise SnapshotListingError(
            f"restic snapshots returned unparseable JSON: {exc}"
        ) from exc

    if not isinstance(raw, list):
        raise SnapshotListingError(
            f"restic snapshots returned non-list JSON: {type(raw).__name__}"
        )

    result: list[dict[str, Any]] = []
    for snap in raw:
        if not isinstance(snap, dict):
            raise SnapshotListingError(
                f"restic snapshots returned non-object item: {type(snap).__name__}"
            )
        result.append(_normalize(snap))

    if use_cache:
        _cache[repo_path] = ([dict(item) for item in result], now + ttl_seconds)

    return result


__all__ = [
    "SnapshotListingError",
    "invalidate",
    "list_snapshots",
    "_clear_cache",
]
