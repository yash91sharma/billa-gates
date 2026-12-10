"""Restic command builders, output parsers, and async execution wrappers.

Every restic argv is assembled here so the live runner and the UI command
preview (`app/services/job_commands.py`) stay in sync. Subprocess spawning and
safety guarantees live in :mod:`app.services.restic_process`.
"""

import asyncio
import json
import os
import re
import time
import uuid as _uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any, TypedDict

from app.core.logging import get_logger, log_call
from app.services import restic_process
from app.services.restic_stream import (
    BackupOutputCollector,
    BoundedOutput,
    format_duration,
    pump_stream,
)

logger = get_logger(__name__)

RESTIC_BIN: str = "restic"

_LOCK_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_TIMEOUT_SECONDS: int = 10
_DEFAULT_PROGRESS_INTERVAL_SECONDS: float = 15.0


class ResticError(Exception):
    """Raised when a restic operation fails or times out."""


class BackupOptions(TypedDict, total=False):
    exclude_patterns: list[str]
    exclude_caches: bool
    exclude_if_present: list[str]
    one_file_system: bool
    no_scan: bool
    tags: list[str]
    compression: str
    pack_size: int
    read_concurrency: int


class RetentionOptions(TypedDict, total=False):
    retain_keep_last: int
    retain_keep_hourly: int
    retain_keep_daily: int
    retain_keep_weekly: int
    retain_keep_monthly: int
    retain_keep_yearly: int
    retain_keep_within: str
    retain_keep_within_hourly: str
    retain_keep_within_daily: str
    retain_keep_within_weekly: str
    retain_keep_within_monthly: str
    retain_keep_within_yearly: str


class LockDetails(TypedDict):
    id: str
    short_id: str
    created_at: datetime | None
    hostname: str | None
    username: str | None
    pid: int | None
    exclusive: bool | None


class PruneSummary(TypedDict):
    prune_bytes_freed: int | None
    prune_bytes_repacked: int | None
    prune_bytes_remaining: int | None
    prune_bytes_remaining_unused: int | None
    prune_packs_removed: int | None
    prune_packs_repacked: int | None


FORGET_FLAG_MAP: dict[str, str] = {
    "retain_keep_last": "--keep-last",
    "retain_keep_hourly": "--keep-hourly",
    "retain_keep_daily": "--keep-daily",
    "retain_keep_weekly": "--keep-weekly",
    "retain_keep_monthly": "--keep-monthly",
    "retain_keep_yearly": "--keep-yearly",
    "retain_keep_within": "--keep-within",
    "retain_keep_within_hourly": "--keep-within-hourly",
    "retain_keep_within_daily": "--keep-within-daily",
    "retain_keep_within_weekly": "--keep-within-weekly",
    "retain_keep_within_monthly": "--keep-within-monthly",
    "retain_keep_within_yearly": "--keep-within-yearly",
}

# Ordered `(kwarg, flag, kind)` spec for `build_backup_args` ("list"|"bool"|"str").
_BACKUP_FLAG_SPECS: tuple[tuple[str, str, str], ...] = (
    ("exclude_patterns", "--exclude", "list"),
    ("exclude_caches", "--exclude-caches", "bool"),
    ("exclude_if_present", "--exclude-if-present", "list"),
    ("one_file_system", "--one-file-system", "bool"),
    ("no_scan", "--no-scan", "bool"),
    ("tags", "--tag", "list"),
    ("compression", "--compression", "str"),
    ("pack_size", "--pack-size", "str"),
    ("read_concurrency", "--read-concurrency", "str"),
)


# ── Pure argv & environment builders ─────────────────────────────────────────


@log_call
def build_restic_env_overrides(repo_path: str, password: str) -> dict[str, str]:
    """Environment overrides passed to every repository restic subprocess."""
    return {
        "RESTIC_REPOSITORY": repo_path,
        "RESTIC_PASSWORD": password,
        "RESTIC_CACHE_DIR": os.environ.get(
            "RESTIC_CACHE_DIR", "/app/data/restic-cache"
        ),
    }


def build_version_args() -> list[str]:
    return [RESTIC_BIN, "version"]


def build_cat_config_args() -> list[str]:
    return [RESTIC_BIN, "cat", "config"]


def build_init_args() -> list[str]:
    return [RESTIC_BIN, "init"]


def build_snapshots_args() -> list[str]:
    return [RESTIC_BIN, "snapshots", "--json", "--no-lock"]


def build_latest_snapshot_args() -> list[str]:
    return [RESTIC_BIN, "snapshots", "--latest", "1", "--json", "--no-lock"]


def build_unlock_args(*, remove_all: bool = False) -> list[str]:
    args = [RESTIC_BIN, "unlock"]
    if remove_all:
        args.append("--remove-all")
    return args


def build_list_locks_args() -> list[str]:
    return [RESTIC_BIN, "list", "locks", "--no-lock"]


def build_cat_lock_args(lock_id: str) -> list[str]:
    return [RESTIC_BIN, "cat", "lock", lock_id, "--no-lock"]


def build_prune_args() -> list[str]:
    return [RESTIC_BIN, "prune", "--json"]


def build_check_args(mode: str, subset_percent: int | str | None) -> list[str]:
    args: list[str] = [RESTIC_BIN, "check"]
    if mode == "full":
        args.append("--read-data")
    elif mode == "subset" and subset_percent is not None:
        args.append(f"--read-data-subset={subset_percent}%")
    return args


def build_backup_args(
    source_path: str,
    *,
    parent_snapshot_id: str | None = None,
    **kwargs: Any,
) -> list[str]:
    """Build argv for `restic backup` from a job's options."""
    args: list[str] = [RESTIC_BIN, "backup", "--host", "billa-gates"]
    if parent_snapshot_id:
        args.extend(["--parent", parent_snapshot_id])

    for key, flag, kind in _BACKUP_FLAG_SPECS:
        value = kwargs.get(key)
        if not value:
            continue
        if kind == "list":
            for item in value:
                args.extend([flag, item])
        elif kind == "bool":
            args.append(flag)
        else:
            # Keep str-Enum values intact (not `str(CompressionMode.max)`).
            args.extend([flag, value if isinstance(value, str) else str(value)])

    args.extend(["--json", source_path])
    return args


def build_forget_args(**retention_flags: Any) -> list[str]:
    """Build argv for `restic forget` with `--group-by ''` and retention flags."""
    args: list[str] = [RESTIC_BIN, "forget", "--group-by", ""]
    for kwarg_name, flag_name in FORGET_FLAG_MAP.items():
        value = retention_flags.get(kwarg_name)
        if value is not None:
            args.extend([flag_name, str(value)])
    return args


# ── Pure output parsers ──────────────────────────────────────────────────────


@log_call
def parse_lock_ids(stdout: str) -> list[str]:
    """Extract 64-char hex lock IDs from `restic list locks` output."""
    return [
        stripped
        for line in stdout.splitlines()
        if _LOCK_ID_RE.fullmatch(stripped := line.strip())
    ]


def _parse_snapshot_time(value: object) -> datetime | None:
    """Parse restic's ISO timestamp into an aware UTC datetime, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@log_call
def parse_lock_details(lock_id: str, stdout: str) -> LockDetails:
    """Parse `restic cat lock` JSON into a LockDetails dict. Never raises."""
    info: LockDetails = {
        "id": lock_id,
        "short_id": lock_id[:8],
        "created_at": None,
        "hostname": None,
        "username": None,
        "pid": None,
        "exclusive": None,
    }
    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError, TypeError, ValueError:
        return info
    if not isinstance(raw, dict):
        return info

    info["created_at"] = _parse_snapshot_time(raw.get("time"))
    if isinstance(hostname := raw.get("hostname"), str) and hostname:
        info["hostname"] = hostname
    if isinstance(username := raw.get("username"), str) and username:
        info["username"] = username
    if isinstance(pid := raw.get("pid"), int) and not isinstance(pid, bool):
        info["pid"] = pid
    if isinstance(exclusive := raw.get("exclusive"), bool):
        info["exclusive"] = exclusive
    return info


def _strict_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@log_call
def parse_prune_summary(stdout: str) -> PruneSummary | None:
    """Extract space/packfile metrics from `restic prune --json` stdout."""
    summary: dict[str, Any] | None = None
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("message_type") == "summary":
            summary = obj

    if summary is None:
        return None

    bytes_raw = summary.get("bytes")
    packs_raw = summary.get("packfiles")
    bytes_map = bytes_raw if isinstance(bytes_raw, dict) else {}
    packs_map = packs_raw if isinstance(packs_raw, dict) else {}

    return PruneSummary(
        prune_bytes_freed=_strict_int(bytes_map.get("remove_total")),
        prune_bytes_repacked=_strict_int(bytes_map.get("repack")),
        prune_bytes_remaining=_strict_int(bytes_map.get("remaining")),
        prune_bytes_remaining_unused=_strict_int(bytes_map.get("remaining_unused")),
        prune_packs_removed=_strict_int(packs_map.get("remove_total")),
        prune_packs_repacked=_strict_int(packs_map.get("repack")),
    )


@log_call
def _newest_snapshot(snapshots: list[Any]) -> dict[str, Any] | None:
    """Select the newest snapshot across all `(host, paths)` groups by UTC instant."""
    if len(snapshots) > 1:
        logger.debug(
            "parent lookup: %d snapshot group(s) returned, selecting newest",
            len(snapshots),
        )

    newest: dict[str, Any] | None = None
    newest_moment: datetime | None = None
    fallback: dict[str, Any] | None = None

    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        fallback = snapshot
        moment = _parse_snapshot_time(snapshot.get("time"))
        if moment is not None and (newest_moment is None or moment >= newest_moment):
            newest, newest_moment = snapshot, moment

    if newest is not None:
        return newest
    if fallback is not None:
        logger.warning(
            "parent lookup: no snapshot carried a readable 'time'; "
            "falling back to the last row restic returned"
        )
    return fallback


# ── Captured-output commands ─────────────────────────────────────────────────


def _launch_failure_message(error: BaseException) -> str:
    return f"restic could not be started: {type(error).__name__}: {error}"


@log_call
async def _run_captured(
    argv: list[str],
    repo_path: str,
    password: str,
    timeout_seconds: float,
    *,
    run_id: _uuid.UUID | None,
    timed_out_message: str,
) -> tuple[int, str, str]:
    """Run a command whose output fits in memory; return `(rc, stdout, stderr)`."""
    outcome = await restic_process.run_restic(
        argv,
        env_overrides=build_restic_env_overrides(repo_path, password),
        timeout_seconds=timeout_seconds,
        run_id=run_id,
    )
    if outcome.timed_out:
        return (-1, "", f"{timed_out_message} after {format_duration(timeout_seconds)}")
    if outcome.error is not None:
        return (-1, "", _launch_failure_message(outcome.error))
    return outcome.returncode, outcome.stdout.decode(), outcome.stderr.decode()


@log_call
async def restic_version() -> str | None:
    """Parse installed restic version. Returns None on any failure."""
    try:
        outcome = await restic_process.run_restic(
            build_version_args(), timeout_seconds=_VERSION_TIMEOUT_SECONDS
        )
        if outcome.error is not None:
            return None
        match = re.search(r"restic\s+([0-9.]+)", outcome.stdout.decode())
        return match.group(1) if match else None
    except Exception:
        return None


@log_call
async def restic_cat_config(
    repo_path: str,
    password: str,
    timeout_seconds: int = 60,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """Check repo exists and password matches."""
    return await _run_captured(
        build_cat_config_args(),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="cat config timed out",
    )


@log_call
async def restic_init(
    repo_path: str,
    password: str,
    timeout_seconds: int = 60,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """Initialize a new restic repo."""
    return await _run_captured(
        build_init_args(),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="init timed out",
    )


@log_call
async def restic_forget(
    repo_path: str,
    password: str,
    timeout_seconds: int,
    *,
    run_id: _uuid.UUID | None = None,
    **retention_flags: Any,
) -> tuple[int, str, str]:
    """Apply retention policy by removing snapshot pointers."""
    return await _run_captured(
        build_forget_args(**retention_flags),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="forget/prune timed out",
    )


@log_call
async def restic_prune(
    repo_path: str,
    password: str,
    timeout_seconds: int,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """Run standalone `restic prune`."""
    return await _run_captured(
        build_prune_args(),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="prune timed out",
    )


@log_call
async def restic_check(
    repo_path: str,
    password: str,
    mode: str,
    subset_percent: int | None,
    timeout_seconds: int,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """Verify repository integrity."""
    return await _run_captured(
        build_check_args(mode, subset_percent),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="check timed out",
    )


@log_call
async def restic_unlock(
    repo_path: str,
    password: str,
    timeout_seconds: int = 60,
    *,
    run_id: _uuid.UUID | None = None,
    remove_all: bool = False,
) -> tuple[int, str, str]:
    """Remove stale locks (or all locks when `remove_all=True`)."""
    return await _run_captured(
        build_unlock_args(remove_all=remove_all),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="unlock timed out",
    )


@log_call
async def restic_list_locks(
    repo_path: str,
    password: str,
    timeout_seconds: int = 60,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """List lock IDs in the repository."""
    return await _run_captured(
        build_list_locks_args(),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="list locks timed out",
    )


@log_call
async def restic_cat_lock(
    repo_path: str,
    password: str,
    lock_id: str,
    timeout_seconds: int = 60,
    *,
    run_id: _uuid.UUID | None = None,
) -> tuple[int, str, str]:
    """Read one lock's JSON metadata."""
    return await _run_captured(
        build_cat_lock_args(lock_id),
        repo_path,
        password,
        timeout_seconds,
        run_id=run_id,
        timed_out_message="cat lock timed out",
    )


@log_call
async def restic_latest_snapshot_id(
    repo_path: str,
    password: str,
    *,
    timeout_seconds: int = 60,
    run_id: _uuid.UUID | None = None,
) -> str | None:
    """Return the ID of the newest snapshot across all groups, or None."""
    outcome = await restic_process.run_restic(
        build_latest_snapshot_args(),
        env_overrides=build_restic_env_overrides(repo_path, password),
        timeout_seconds=timeout_seconds,
        run_id=run_id,
    )
    if outcome.timed_out:
        raise ResticError(
            f"snapshots command timed out after {timeout_seconds} seconds"
        ) from outcome.error
    if outcome.error is not None:
        raise ResticError(
            f"failed to launch restic snapshots: {outcome.error}"
        ) from outcome.error
    if outcome.returncode != 0:
        raise ResticError(
            f"snapshots command failed with exit code {outcome.returncode}: "
            f"{outcome.stderr.decode()}"
        )
    try:
        snapshots = json.loads(outcome.stdout.decode())
    except json.JSONDecodeError as exc:
        raise ResticError(f"snapshots command returned malformed JSON: {exc}") from exc
    if not isinstance(snapshots, list):
        raise ResticError(
            f"snapshots command returned non-list JSON: {type(snapshots).__name__}"
        )
    if not snapshots:
        return None
    newest = _newest_snapshot(snapshots)
    if newest is None:
        raise ResticError("snapshots command returned no usable snapshot record")
    snap_id = newest.get("id")
    if not isinstance(snap_id, str):
        raise ResticError("snapshots command returned snapshot without a string ID")
    return snap_id


# ── Streamed backup command ──────────────────────────────────────────────────


@log_call
async def restic_backup(
    repo_path: str,
    password: str,
    source_path: str,
    timeout_seconds: int,
    *,
    parent_snapshot_id: str | None = None,
    run_id: _uuid.UUID | None = None,
    on_output: Callable[[str], Awaitable[None]] | None = None,
    progress_interval_seconds: float | None = None,
    **kwargs: Any,
) -> tuple[int, str, str, dict[str, Any] | None]:
    """Run `restic backup` with O(1)-memory streaming output."""
    args: list[str] = build_backup_args(
        source_path, parent_snapshot_id=parent_snapshot_id, **kwargs
    )
    collector = BackupOutputCollector(password)
    stderr_output = BoundedOutput(password)
    interval = (
        _DEFAULT_PROGRESS_INTERVAL_SECONDS
        if progress_interval_seconds is None
        else progress_interval_seconds
    )
    next_flush = 0.0

    async def _handle_stdout_line(line: str) -> None:
        nonlocal next_flush
        collector.feed(line)
        if on_output is None:
            return
        now = time.monotonic()
        if now < next_flush:
            return
        next_flush = now + interval
        try:
            await on_output(collector.text())
        except Exception as exc:
            logger.warning("progress flush failed (non-fatal): %r", exc)

    async def _handle_stderr_line(line: str) -> None:
        stderr_output.add(stderr_output.scrub(line.rstrip("\r")))

    async def _consume(proc: asyncio.subprocess.Process) -> None:
        if proc.stdout is None or proc.stderr is None:
            raise RuntimeError("restic subprocess pipes are unavailable")
        await asyncio.gather(
            pump_stream(proc.stdout, _handle_stdout_line),
            pump_stream(proc.stderr, _handle_stderr_line),
        )
        await proc.wait()

    outcome = await restic_process.run_restic(
        args,
        env_overrides=build_restic_env_overrides(repo_path, password),
        timeout_seconds=timeout_seconds,
        run_id=run_id,
        consume=_consume,
    )

    if outcome.timed_out:
        return (
            -1,
            collector.text(),
            f"backup timed out after {format_duration(timeout_seconds)}",
            None,
        )
    if outcome.error is not None:
        return (-1, "", _launch_failure_message(outcome.error), None)

    summary = collector.summary if outcome.returncode in (0, 3) else None
    return outcome.returncode, collector.text(), stderr_output.text(), summary
