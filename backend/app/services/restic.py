"""The restic command surface: one async wrapper per restic subcommand.

Pure argv/env builders live in :mod:`app.services.restic_args` and pure output
parsers live in :mod:`app.services.restic_parse`; both are re-exported here so
callers and tests keep a single stable import surface.

Subprocess spawning and safety guarantees (registry, timeout, SIGTERM before
SIGKILL, contained launch failures) live in :mod:`app.services.restic_process`.
"""

import asyncio
import json
import re
import time
import uuid as _uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.logging import get_logger, log_call
from app.services import restic_process
from app.services.restic_args import (
    FORGET_FLAG_MAP,
    RESTIC_BIN,
    BackupOptions,
    RetentionOptions,
    build_backup_args,
    build_cat_config_args,
    build_cat_lock_args,
    build_check_args,
    build_forget_args,
    build_init_args,
    build_latest_snapshot_args,
    build_list_locks_args,
    build_prune_args,
    build_restic_env_overrides,
    build_snapshots_args,
    build_unlock_args,
    build_version_args,
)
from app.services.restic_parse import (
    LockDetails,
    _newest_snapshot,
    _parse_snapshot_time,
    parse_lock_details,
    parse_lock_ids,
)
from app.services.restic_stream import (
    BackupOutputCollector,
    BoundedOutput,
    format_duration,
    pump_stream,
)

logger = get_logger(__name__)

__all__ = [
    "BackupOptions",
    "FORGET_FLAG_MAP",
    "LockDetails",
    "RESTIC_BIN",
    "ResticError",
    "RetentionOptions",
    "_newest_snapshot",
    "_parse_snapshot_time",
    "build_backup_args",
    "build_cat_config_args",
    "build_cat_lock_args",
    "build_check_args",
    "build_forget_args",
    "build_init_args",
    "build_latest_snapshot_args",
    "build_list_locks_args",
    "build_prune_args",
    "build_restic_env_overrides",
    "build_snapshots_args",
    "build_unlock_args",
    "build_version_args",
    "parse_lock_details",
    "parse_lock_ids",
    "restic_backup",
    "restic_cat_config",
    "restic_cat_lock",
    "restic_check",
    "restic_forget",
    "restic_init",
    "restic_latest_snapshot_id",
    "restic_list_locks",
    "restic_prune",
    "restic_unlock",
    "restic_version",
]


class ResticError(Exception):
    """Raised when a restic operation fails or times out."""


# ── The captured-output commands ─────────────────────────────────────────────


def _launch_failure_message(error: BaseException) -> str:
    """What to put in the stderr slot when restic never ran."""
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
    """Run a command whose output fits in memory; return (rc, stdout, stderr)."""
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


# `restic version` is bounded far tighter than any repository command: it
# touches no backend, so anything slower than this is a broken binary.
_VERSION_TIMEOUT_SECONDS: int = 10


@log_call
async def restic_version() -> str | None:
    """Parse restic version. Returns None on any failure."""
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
    """Check repo exists and password correct."""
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
    """Standalone prune (no retention flags). Returns (returncode, stdout, stderr)."""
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
    """Verify repo integrity."""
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
    """Remove locks — stale ones by default, all of them with `remove_all`."""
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
    """List the repository's lock ids, one per line on stdout."""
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
    """One lock's metadata as JSON on stdout."""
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
    """Return the id of the most recent snapshot in the repo, or None."""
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


# ── The streamed command ─────────────────────────────────────────────────────

_DEFAULT_PROGRESS_INTERVAL_SECONDS: float = 15.0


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
    """Run a backup with bounded streaming output."""
    args: list[str] = build_backup_args(
        source_path, parent_snapshot_id=parent_snapshot_id, **kwargs
    )

    collector = BackupOutputCollector(password)
    stderr_output = BoundedOutput(password)
    interval: float = (
        _DEFAULT_PROGRESS_INTERVAL_SECONDS
        if progress_interval_seconds is None
        else progress_interval_seconds
    )
    next_flush: float = 0.0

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
        stdout_stream = proc.stdout
        stderr_stream = proc.stderr
        if stdout_stream is None or stderr_stream is None:
            raise RuntimeError("restic subprocess pipes are unavailable")
        await asyncio.gather(
            pump_stream(stdout_stream, _handle_stdout_line),
            pump_stream(stderr_stream, _handle_stderr_line),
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
