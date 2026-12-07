"""The three run pipelines: backup, prune and integrity check.

This module is the *story* of a run — which restic command is issued, in what
order, and what each exit code means. The machinery every run needs is owned
elsewhere and shared by all three pipelines, so that a fix lands once:

* :mod:`app.services.run_dispatch` — the per-job lock, the overlap check, and
  the tracked background task. All four triggers (schedule, Run Now, Prune,
  Integrity Check) go through it, which is what stops two restic processes
  from being pointed at one repository.
* :mod:`app.services.run_records` — every write to the ``BackupRun`` row, and
  the invariants a finished run must satisfy (closed out, step statuses never
  NULL, a cancel outranking whatever the interrupted step recorded).
* :mod:`app.services.run_notifications` — the one read of ``AppSettings`` a
  pipeline makes, and the pushes it gates on the operator's per-event switches.
* :mod:`app.services.run_output` — the parsing and formatting of restic's
  streams into the text the run page shows.

What stays here: the mount sentinels, the source-path and option builders (the
Job detail page's command preview is assembled from the same functions —
app/services/job_commands.py), and the pipelines themselves.
"""

import asyncio
import os
import uuid
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import config as config_module
from app.core import fs
from app.core.crypto import open_secret
from app.core.logging import get_logger, log_call
from app.db.database import engine
from app.db.models import (
    BackupJob,
    BackupRun,
    CheckStatus,
    PruneStatus,
    RunKind,
    RunStatus,
    TriggeredBy,
)
from app.services import (
    destination_usage,
    process_registry,
    repository,
    restic,
    run_dispatch,
    run_output,
    run_records,
    snapshot_listing,
)
from app.services.restic_args import BackupOptions, RetentionOptions

# The live-run bookkeeping belongs to run_dispatch, which is the only thing
# that mutates it. Re-exported here because this module is what the API layer
# and the scheduler deal with: `backup_runner.active_jobs` and
# `run_dispatch.active_jobs` are the same objects, so a `.clear()` or a
# `.pop()` through either name is seen by both. Never rebind these names — that
# would split them into two sets and quietly disable the overlap check.
from app.services.run_dispatch import active_jobs, job_locks  # noqa: F401
from app.services.run_notifications import RunNotifier, RunSettings
from app.services.run_output import RETENTION_SKIPPED_PARTIAL_NOTE

logger = get_logger(__name__)

SOURCES_ROOT: str = "/sources"
DESTINATIONS_ROOT: str = "/destinations"

# The marker file that proves a drive is really attached (see the two checks
# below). Also named on the Restore card, which is how an operator recognizes
# the right drive on another computer.
SENTINEL_FILENAME: str = ".billa_gates_check"

# Restic exit codes (stable contract since 0.17).
RESTIC_RC_REPO_NOT_FOUND: int = repository.RESTIC_RC_REPO_NOT_FOUND
RESTIC_RC_LOCK_FAILED: int = repository.RESTIC_RC_LOCK_FAILED
RESTIC_RC_WRONG_PASSWORD: int = repository.RESTIC_RC_WRONG_PASSWORD


def _session_factory() -> async_sessionmaker[AsyncSession]:
    """The session factory the pipelines write through.

    Built per call rather than at import so `engine` is read at run time — the
    test suite patches this module's `engine` to point a whole pipeline at an
    in-memory database.
    """
    return run_records.session_factory(engine)


# ── Mount sentinels and job option builders ──────────────────────────────────


@log_call
def build_source_path(source_label: str) -> str:
    """Return the path a run actually reads: ``/sources/<label>``."""
    return os.path.join(SOURCES_ROOT, source_label)


@log_call
def check_mount_file_exists(source_label: str) -> bool:
    """Verify that the backup source contains the sentinel check file."""
    check_file_path = os.path.join(build_source_path(source_label), SENTINEL_FILENAME)
    return os.path.exists(check_file_path)


@log_call
def check_destination_mount_file_exists(destination_label: str) -> bool:
    """Verify that the destination mount contains the required sentinel check file."""
    check_file_path = os.path.join(
        DESTINATIONS_ROOT, destination_label, SENTINEL_FILENAME
    )
    return os.path.exists(check_file_path)


def _destination_sentinel_error(destination_label: str) -> str:
    """The message every pipeline uses when the destination sentinel is absent."""
    return (
        f"Destination mount check failed: '.billa_gates_check' file was not "
        f"found at the root of the destination mount "
        f"'/destinations/{destination_label}' (or the mount did not respond "
        f"within the probe timeout)."
    )


BACKUP_OPTION_FIELDS: tuple[str, ...] = (
    "exclude_patterns",
    "exclude_caches",
    "exclude_if_present",
    "one_file_system",
    "no_scan",
    "tags",
    "compression",
    "pack_size",
    "read_concurrency",
)

RETENTION_FIELDS: tuple[str, ...] = (
    "retain_keep_last",
    "retain_keep_hourly",
    "retain_keep_daily",
    "retain_keep_weekly",
    "retain_keep_monthly",
    "retain_keep_yearly",
    "retain_keep_within",
    "retain_keep_within_hourly",
    "retain_keep_within_daily",
    "retain_keep_within_weekly",
    "retain_keep_within_monthly",
    "retain_keep_within_yearly",
)


@log_call
def build_backup_kwargs(job: BackupJob) -> BackupOptions:
    """The `restic backup` option kwargs this job produces."""
    return cast(
        BackupOptions,
        {
            field: getattr(job, field)
            for field in BACKUP_OPTION_FIELDS
            if getattr(job, field) is not None
        },
    )


@log_call
def build_retention_kwargs(job: BackupJob) -> RetentionOptions:
    """The `restic forget` retention kwargs this job produces."""
    return cast(
        RetentionOptions,
        {
            field: getattr(job, field)
            for field in RETENTION_FIELDS
            if getattr(job, field) is not None
        },
    )


# ── Shared pipeline steps ────────────────────────────────────────────────────


@dataclass
class BackupStepOutcome:
    """Result carried out of the `restic backup` execution step."""

    backup_success: bool = False
    backup_warning: bool = False
    failed_item_count: int = 0
    scan_errors_found: bool = False
    scan_error_count: int = 0
    stdout: str = ""
    summary: dict[str, Any] | None = None


async def _finalize_if_canceled(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    run_id: uuid.UUID,
    *,
    job_id: uuid.UUID,
    kind_label: str,
) -> bool:
    """Finalize the run as canceled if the user's Stop click has landed."""
    if not process_registry.is_canceled(run_id):
        return False

    run = await run_records.cancel(factory, run_id)
    await notifier.canceled(run.duration_seconds if run else 0, kind_label=kind_label)
    process_registry.clear_canceled(run_id)
    logger.info(
        "job_id=%s run_id=%s status=canceled reason=user_canceled", job_id, run_id
    )
    return True


async def _fail_missing_destination_sentinel(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    job: BackupJob,
    run_id: uuid.UUID,
    *,
    kind_label: str,
    duration_seconds: int | None = None,
) -> None:
    """Finalize a run as failed because the destination sentinel is absent."""
    error_msg = _destination_sentinel_error(job.destination_label)
    logger.error(
        "job_id=%s run_id=%s step=verify_mount error=destination_mount_check_failed "
        "destination_label=%s",
        job.id,
        run_id,
        job.destination_label,
    )
    await run_records.finalize(
        factory,
        run_id,
        status=RunStatus.failed,
        error_output=error_msg,
        duration_seconds=duration_seconds,
    )
    await notifier.failed(error_msg, kind_label=kind_label)


async def _attempt_stale_unlock(
    repo_path: str,
    password: str,
    metadata_timeout: int,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    step: str,
) -> None:
    """Best-effort stale lock removal before a single rc=11 retry."""
    try:
        await restic.restic_unlock(repo_path, password, metadata_timeout, run_id=run_id)
    except Exception as exc:
        logger.warning(
            "job_id=%s run_id=%s step=%s unlock_exception error=%r",
            job_id,
            run_id,
            step,
            exc,
        )


# ── Triggers ─────────────────────────────────────────────────────────────────


async def trigger_run(
    job_id: uuid.UUID,
    triggered_by: TriggeredBy = TriggeredBy.scheduler,
) -> str | None:
    """Start a backup run. The entry point for both the scheduler and the API."""
    return await run_dispatch.dispatch(
        _session_factory(),
        job_id,
        kind=RunKind.backup,
        triggered_by=triggered_by,
        pipeline=lambda run_id: run_backup(job_id, run_id),
        log_label="trigger_run",
    )


async def trigger_prune(
    job_id: uuid.UUID,
    triggered_by: TriggeredBy = TriggeredBy.manual,
) -> str | None:
    """Start a standalone `restic prune` run."""
    return await run_dispatch.dispatch(
        _session_factory(),
        job_id,
        kind=RunKind.prune,
        triggered_by=triggered_by,
        pipeline=lambda run_id: run_prune(job_id, run_id),
        log_label="trigger_prune",
    )


async def trigger_check(
    job_id: uuid.UUID,
    triggered_by: TriggeredBy = TriggeredBy.manual,
    check_mode: str = "structural",
    subset_percent: int | None = None,
    timeout_hours: int | None = None,
) -> str | None:
    """Start a standalone `restic check` verification run."""
    return await run_dispatch.dispatch(
        _session_factory(),
        job_id,
        kind=RunKind.check,
        triggered_by=triggered_by,
        pipeline=lambda run_id: run_check(
            job_id, run_id, check_mode, subset_percent, timeout_hours
        ),
        log_label="trigger_check",
    )


# ── Backup pipeline steps ────────────────────────────────────────────────────


async def _abort_preflight(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    run_id: uuid.UUID,
    message: str,
    *,
    fallback: str = "Unknown error",
) -> None:
    """Fail the run before any snapshot could have been written (duration=0)."""
    await run_records.finalize(
        factory,
        run_id,
        status=RunStatus.failed,
        error_output=message,
        duration_seconds=0,
    )
    await notifier.failed(message, fallback=fallback)


async def _verify_backup_mounts(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    job: BackupJob,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
) -> str | None:
    """Verify source and destination sentinels; return `source_path` or None."""
    logger.debug("job_id=%s run_id=%s step=verify_mount", job_id, run_id)
    source_path: str = build_source_path(job.source_label)
    if not await fs.run_probe(check_mount_file_exists, job.source_label, default=False):
        logger.error(
            "job_id=%s run_id=%s step=verify_mount error=mount_check_failed "
            "source_label=%s",
            job_id,
            run_id,
            job.source_label,
        )
        await _abort_preflight(
            factory,
            notifier,
            run_id,
            f"Mount check failed: '.billa_gates_check' file was not found "
            f"at the root of the backup source '{source_path}' "
            f"(or the mount did not respond within the probe timeout).",
        )
        return None

    if not await fs.run_probe(
        check_destination_mount_file_exists, job.destination_label, default=False
    ):
        await _fail_missing_destination_sentinel(
            factory,
            notifier,
            job,
            run_id,
            kind_label="Backup",
            duration_seconds=0,
        )
        return None

    return source_path


async def _check_repo_init(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    repo_path: str,
    job_password: str,
    metadata_timeout: int,
) -> bool:
    """Verify repo reachability & password via `restic cat config`. True to continue."""
    logger.debug(
        "job_id=%s run_id=%s step=init_check repo_path=%s", job_id, run_id, repo_path
    )

    async def _fail(message: str, *, log_tag: str) -> bool:
        logger.error(
            "job_id=%s run_id=%s step=init_check error=%s", job_id, run_id, log_tag
        )
        await _abort_preflight(
            factory,
            notifier,
            run_id,
            message,
            fallback="Unknown error during init check",
        )
        return False

    rc, _, stderr = await restic.restic_cat_config(
        repo_path, job_password, metadata_timeout, run_id=run_id
    )
    if await _finalize_if_canceled(
        factory, notifier, run_id, job_id=job_id, kind_label="Backup"
    ):
        return False

    if rc == RESTIC_RC_LOCK_FAILED:
        logger.warning(
            "job_id=%s run_id=%s step=init_check rc=11 stale_lock_suspected "
            "attempting_unlock_and_retry",
            job_id,
            run_id,
        )
        await _attempt_stale_unlock(
            repo_path,
            job_password,
            metadata_timeout,
            job_id=job_id,
            run_id=run_id,
            step="init_check",
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return False
        rc, _, stderr = await restic.restic_cat_config(
            repo_path, job_password, metadata_timeout, run_id=run_id
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return False
        if rc == RESTIC_RC_LOCK_FAILED:
            return await _fail(
                f"Repository is locked and could not be unlocked: {stderr}",
                log_tag="lock_failed",
            )

    if rc == RESTIC_RC_WRONG_PASSWORD:
        return await _fail(
            "Repository password is incorrect. Verify the password "
            "matches the one used when the repo was initialized.\n\n"
            f"restic stderr: {stderr}",
            log_tag="wrong_password",
        )

    if rc == RESTIC_RC_REPO_NOT_FOUND:
        return await _fail(
            f"Repository not found at '{repo_path}' (restic exit code 10). "
            f"It is created when the job is created, so it should be "
            f"present. Refusing to initialize a new, empty repository over "
            f"the job's history. If the backup disk was replaced or the "
            f"destination folder was renamed or moved, move the existing "
            f"repository directory to this path before running "
            f"again.\n\nrestic stderr: {stderr}",
            log_tag="repo_missing",
        )

    if rc != 0:
        return await _fail(
            run_output.format_step_error(
                "Repository access", rc, stderr, command="cat"
            ),
            log_tag=run_output.failure_slug(rc),
        )

    return True


async def _run_auto_unlock(
    repo_path: str,
    job_password: str,
    metadata_timeout: int,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
) -> None:
    """Clear stale locks before backup when auto_unlock is enabled (non-fatal)."""
    try:
        unlock_rc, _, unlock_err = await restic.restic_unlock(
            repo_path, job_password, metadata_timeout, run_id=run_id
        )
        if unlock_rc == 0:
            logger.info(
                "job_id=%s run_id=%s step=auto_unlock status=ok", job_id, run_id
            )
        else:
            logger.warning(
                "job_id=%s run_id=%s step=auto_unlock status=nonzero rc=%s error=%r",
                job_id,
                run_id,
                unlock_rc,
                unlock_err,
            )
    except Exception as exc:
        logger.warning(
            "job_id=%s run_id=%s step=auto_unlock status=exception error=%r",
            job_id,
            run_id,
            exc,
        )


async def _lookup_parent_snapshot(
    factory: run_records.SessionFactory,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    repo_path: str,
    job_password: str,
    metadata_timeout: int,
) -> tuple[bool, str | None]:
    """Resolve the newest snapshot id for `--parent`, recording failure on error."""
    try:
        parent_id = await restic.restic_latest_snapshot_id(
            repo_path,
            job_password,
            timeout_seconds=metadata_timeout,
            run_id=run_id,
        )
        logger.info(
            "job_id=%s run_id=%s step=parent_lookup parent_snapshot_id=%s",
            job_id,
            run_id,
            parent_id,
        )
        return True, parent_id
    except restic.ResticError as exc:
        logger.error(
            "job_id=%s run_id=%s step=parent_lookup status=failed error=%r",
            job_id,
            run_id,
            exc,
        )
        await run_records.update(
            factory,
            run_id,
            status=RunStatus.failed,
            error_output=f"Could not read the snapshot list: {exc}",
        )
        return False, None


async def _execute_backup_step(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    job: BackupJob,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    repo_path: str,
    job_password: str,
    source_path: str,
    parent_snapshot_id: str | None,
    timeout_seconds: int,
    timeout_hours: int,
    metadata_timeout: int,
) -> BackupStepOutcome | None:
    """Run `restic backup` (with single rc=11 unlock+retry). None if canceled."""

    async def _persist_output_snapshot(output_text: str) -> None:
        await run_records.update(factory, run_id, backup_output=output_text)

    logger.info(
        "job_id=%s run_id=%s step=backup_execution source_path=%s timeout_seconds=%s",
        job_id,
        run_id,
        source_path,
        timeout_seconds,
    )
    backup_kwargs = build_backup_kwargs(job)
    outcome = BackupStepOutcome()

    try:
        rc, stdout, stderr, summary = await restic.restic_backup(
            repo_path,
            job_password,
            source_path,
            timeout_seconds,
            parent_snapshot_id=parent_snapshot_id,
            run_id=run_id,
            on_output=_persist_output_snapshot,
            **backup_kwargs,
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return None

        if rc == RESTIC_RC_LOCK_FAILED:
            logger.warning(
                "job_id=%s run_id=%s step=backup_execution rc=11 stale_lock_suspected "
                "attempting_unlock_and_retry",
                job_id,
                run_id,
            )
            await _attempt_stale_unlock(
                repo_path,
                job_password,
                metadata_timeout,
                job_id=job_id,
                run_id=run_id,
                step="lock_retry",
            )
            if await _finalize_if_canceled(
                factory, notifier, run_id, job_id=job_id, kind_label="Backup"
            ):
                return None
            rc, stdout, stderr, summary = await restic.restic_backup(
                repo_path,
                job_password,
                source_path,
                timeout_seconds,
                parent_snapshot_id=parent_snapshot_id,
                run_id=run_id,
                on_output=_persist_output_snapshot,
                **backup_kwargs,
            )
            if await _finalize_if_canceled(
                factory, notifier, run_id, job_id=job_id, kind_label="Backup"
            ):
                return None

        outcome.stdout = stdout
        outcome.summary = summary

        if rc == 0:
            outcome.backup_success = True
            scan_errors = run_output.extract_failed_items(stderr)
            outcome.scan_error_count = len(scan_errors)
            logger.info(
                "job_id=%s run_id=%s step=backup_execution status=success "
                "scan_errors=%d",
                job_id,
                run_id,
                outcome.scan_error_count,
            )
            if scan_errors:
                outcome.scan_errors_found = True
                logger.warning(
                    "job_id=%s run_id=%s step=backup_execution rc=0 "
                    "scan_errors_swallowed count=%d first=%s",
                    job_id,
                    run_id,
                    outcome.scan_error_count,
                    scan_errors[:3],
                )
                await run_records.update(
                    factory,
                    run_id,
                    error_output=run_output.format_scan_errors(scan_errors),
                )
        elif rc == 3:
            outcome.backup_success = True
            outcome.backup_warning = True
            failed_items = run_output.extract_failed_items(stderr, stdout)
            outcome.failed_item_count = len(failed_items)
            logger.warning(
                "job_id=%s run_id=%s step=backup_execution status=warning rc=3 "
                "failed_items=%d first_failed=%s",
                job_id,
                run_id,
                outcome.failed_item_count,
                failed_items[:3],
            )
            await run_records.update(
                factory,
                run_id,
                error_output=run_output.format_partial_backup_error(
                    failed_items, stderr
                ),
            )
        else:
            logger.error(
                "job_id=%s run_id=%s step=backup_execution status=failed rc=%s "
                "reason=%s",
                job_id,
                run_id,
                rc,
                run_output.failure_slug(rc),
            )
            json_errors = run_output.extract_failed_items(stderr, stdout)
            await run_records.update(
                factory,
                run_id,
                status=RunStatus.failed,
                error_output=run_output.format_backup_error(rc, json_errors, stderr),
            )
    except asyncio.TimeoutError:
        logger.error(
            "job_id=%s run_id=%s step=backup_execution error=timeout timeout_hours=%d",
            job_id,
            run_id,
            timeout_hours,
        )
        await run_records.update(
            factory,
            run_id,
            status=RunStatus.failed,
            error_output=f"Backup timed out after {timeout_hours} hours",
        )

    return outcome


async def _record_backup_stats(
    factory: run_records.SessionFactory,
    run_id: uuid.UUID,
    outcome: BackupStepOutcome,
) -> None:
    """Persist filtered backup output and summary stats onto the run row."""
    stats: dict[str, Any] = {
        "backup_output": run_output.filter_backup_output(outcome.stdout)
    }
    if outcome.summary:
        stats.update(
            {
                "files_new": outcome.summary.get("files_new"),
                "files_changed": outcome.summary.get("files_changed"),
                "files_unmodified": outcome.summary.get("files_unmodified"),
                "dirs_new": outcome.summary.get("dirs_new"),
                "dirs_changed": outcome.summary.get("dirs_changed"),
                "dirs_unmodified": outcome.summary.get("dirs_unmodified"),
                "data_added_bytes": outcome.summary.get("data_added"),
                "data_added_packed_bytes": outcome.summary.get("data_added_packed"),
                "total_bytes_processed": outcome.summary.get("total_bytes_processed"),
                "snapshot_id": outcome.summary.get("snapshot_id"),
            }
        )
    await run_records.update(factory, run_id, **stats)


async def _apply_retention_step(
    factory: run_records.SessionFactory,
    notifier: RunNotifier,
    job: BackupJob,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    repo_path: str,
    job_password: str,
    timeout_seconds: int,
    backup_warning: bool,
) -> tuple[bool, bool] | None:
    """Run `restic forget` when configured; return `(failed, skipped_partial)`."""
    logger.debug("job_id=%s run_id=%s step=forget", job_id, run_id)
    retention_kwargs = build_retention_kwargs(job)

    if retention_kwargs and backup_warning:
        logger.warning(
            "job_id=%s run_id=%s step=forget skipped reason=partial_backup",
            job_id,
            run_id,
        )
        await run_records.update(
            factory,
            run_id,
            prune_status=PruneStatus.skipped,
            prune_error_output=RETENTION_SKIPPED_PARTIAL_NOTE,
        )
        return False, True

    if retention_kwargs:
        logger.info(
            "job_id=%s run_id=%s step=forget applying_retention", job_id, run_id
        )
        rc, _, forget_err = await restic.restic_forget(
            repo_path,
            job_password,
            timeout_seconds,
            run_id=run_id,
            **retention_kwargs,
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return None

        if rc == 0:
            await run_records.update(factory, run_id, prune_status=PruneStatus.passed)
            logger.info("job_id=%s run_id=%s step=forget status=passed", job_id, run_id)
            return False, False

        await run_records.update(
            factory,
            run_id,
            prune_status=PruneStatus.failed,
            prune_error_output=run_output.format_step_error(
                "Retention (restic forget)",
                rc,
                forget_err,
                command="forget",
            ),
        )
        logger.warning(
            "job_id=%s run_id=%s step=forget status=failed rc=%s reason=%s",
            job_id,
            run_id,
            rc,
            run_output.failure_slug(rc),
        )
        return True, False

    logger.info(
        "job_id=%s run_id=%s step=forget skipped reason=no_retention", job_id, run_id
    )
    await run_records.update(factory, run_id, prune_status=PruneStatus.skipped)
    return False, False


async def _send_completion_notification(
    notifier: RunNotifier,
    final_run: BackupRun,
    outcome: BackupStepOutcome,
    *,
    retention_failed: bool,
    retention_skipped_partial: bool,
) -> None:
    """Dispatch the completion push matching the finalized run status."""
    if final_run.status == RunStatus.success:
        await notifier.backup_succeeded(
            final_run.duration_seconds, final_run.files_changed
        )
    elif final_run.status == RunStatus.warning:
        reasons: list[str] = []
        if outcome.backup_warning and outcome.failed_item_count:
            reasons.append(
                f"{outcome.failed_item_count} item(s) could not be read; "
                "snapshot was still saved"
            )
        elif outcome.backup_warning:
            reasons.append("some files could not be read; snapshot was still saved")
        if outcome.scan_errors_found:
            reasons.append(
                f"{outcome.scan_error_count} item(s) could not be read while "
                "sizing the source; the snapshot was saved, but the "
                "size and percentage reported for this run were "
                "computed against an under-counted source"
            )
        if retention_failed:
            reasons.append(
                "retention (restic forget) failed — old snapshots were "
                "not removed, so the repository will keep growing"
            )
        if retention_skipped_partial:
            reasons.append(
                "retention was held back so an incomplete snapshot "
                "could not push a complete one out of the policy — "
                "the repository keeps growing until a clean backup runs"
            )
        await notifier.backup_warned(final_run.duration_seconds, reasons)
    elif final_run.status == RunStatus.failed:
        await notifier.failed(final_run.error_output)


# ── The backup pipeline ──────────────────────────────────────────────────────


async def run_backup(job_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """The backup lifecycle, against a pre-created `running` BackupRun row."""
    factory = _session_factory()

    async with factory() as s:
        job: BackupJob | None = await s.get(BackupJob, str(job_id))

    if not job:
        logger.warning("job_id=%s not found in database", job_id)
        return

    logger.info("job_id=%s run_id=%s backup_started", job_id, run_id)

    try:
        # Step 1: Validate password
        logger.debug("job_id=%s run_id=%s step=validate_password", job_id, run_id)
        job_password: str = open_secret(
            job.restic_password, config_module.settings.bg_secret_key
        )
        if not job_password:
            logger.error(
                "job_id=%s run_id=%s step=validate_password "
                "error=no_password_configured",
                job_id,
                run_id,
            )
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.failed,
                error_output="No restic password configured for this job.",
                duration_seconds=0,
            )
            return

        settings: RunSettings = await RunSettings.load(factory)
        notifier: RunNotifier = settings.notifier(
            job.name, factory=factory, run_path=f"/runs/{run_id}"
        )

        # Step 2: Mount verification
        source_path = await _verify_backup_mounts(
            factory, notifier, job, job_id, run_id
        )
        if source_path is None:
            return

        # Step 3: Start notification
        logger.debug("job_id=%s run_id=%s step=start_notification", job_id, run_id)
        await notifier.backup_started(job.source_label, job.destination_label)

        repo_path: str = repository.build_repo_path(job.destination_label, job.name)
        metadata_timeout: int = settings.metadata_timeout_seconds

        # Step 4: Init check
        if not await _check_repo_init(
            factory,
            notifier,
            job_id=job_id,
            run_id=run_id,
            repo_path=repo_path,
            job_password=job_password,
            metadata_timeout=metadata_timeout,
        ):
            return

        # Step 5: Auto-unlock
        if settings.auto_unlock:
            await _run_auto_unlock(
                repo_path,
                job_password,
                metadata_timeout,
                job_id=job_id,
                run_id=run_id,
            )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return

        # Step 6: Parent lookup + Backup
        timeout_hours: int = job.timeout_hours or settings.default_job_timeout_hours
        timeout_seconds: int = timeout_hours * 3600

        parent_lookup_success, parent_snapshot_id = await _lookup_parent_snapshot(
            factory,
            job_id=job_id,
            run_id=run_id,
            repo_path=repo_path,
            job_password=job_password,
            metadata_timeout=metadata_timeout,
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Backup"
        ):
            return

        outcome = BackupStepOutcome()
        if parent_lookup_success:
            executed = await _execute_backup_step(
                factory,
                notifier,
                job,
                job_id=job_id,
                run_id=run_id,
                repo_path=repo_path,
                job_password=job_password,
                source_path=source_path,
                parent_snapshot_id=parent_snapshot_id,
                timeout_seconds=timeout_seconds,
                timeout_hours=timeout_hours,
                metadata_timeout=metadata_timeout,
            )
            if executed is None:
                return
            outcome = executed

        # Steps 7 & 8: Record stats and apply retention
        retention_failed = False
        retention_skipped_partial = False
        if outcome.backup_success:
            await _record_backup_stats(factory, run_id, outcome)
            retention_result = await _apply_retention_step(
                factory,
                notifier,
                job,
                job_id=job_id,
                run_id=run_id,
                repo_path=repo_path,
                job_password=job_password,
                timeout_seconds=timeout_seconds,
                backup_warning=outcome.backup_warning,
            )
            if retention_result is None:
                return
            retention_failed, retention_skipped_partial = retention_result
            snapshot_listing.invalidate(repo_path)

        # Step 9: Finalize
        has_warning = (
            outcome.backup_warning or retention_failed or outcome.scan_errors_found
        )
        final_run = await run_records.finalize(
            factory,
            run_id,
            status=RunStatus.warning if has_warning else RunStatus.success,
            only_if_running=True,
        )

        # Step 10: Completion notification
        if final_run:
            await _send_completion_notification(
                notifier,
                final_run,
                outcome,
                retention_failed=retention_failed,
                retention_skipped_partial=retention_skipped_partial,
            )

    except Exception as exc:
        logger.exception(
            "job_id=%s run_id=%s backup_runner_crashed error=%r", job_id, run_id, exc
        )
        await run_records.crash(
            factory, run_id, error_output=run_records.crash_message("Backup", exc)
        )
    finally:
        destination_usage.invalidate(job.destination_label)
        await run_records.trim_history(factory, str(job_id))
        logger.info("job_id=%s run_id=%s backup_completed", job_id, run_id)


# ── The prune pipeline ───────────────────────────────────────────────────────


async def run_prune(job_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """Execute `restic prune` for a job's repo and finalize the run row."""
    factory = _session_factory()

    async with factory() as s:
        job: BackupJob | None = await s.get(BackupJob, str(job_id))

    if not job:
        logger.warning("run_prune job_id=%s not found in database", job_id)
        return

    logger.info("job_id=%s run_id=%s prune_started", job_id, run_id)

    try:
        settings: RunSettings = await RunSettings.load(factory)
        notifier: RunNotifier = settings.notifier(
            job.name, factory=factory, run_path=f"/runs/{run_id}"
        )

        prune_timeout: int = (
            job.timeout_hours or settings.default_job_timeout_hours
        ) * 3600
        repo_path: str = repository.build_repo_path(job.destination_label, job.name)

        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Prune"
        ):
            return

        if not await fs.run_probe(
            check_destination_mount_file_exists, job.destination_label, default=False
        ):
            await _fail_missing_destination_sentinel(
                factory, notifier, job, run_id, kind_label="Prune"
            )
            return

        prune_password = open_secret(
            job.restic_password, config_module.settings.bg_secret_key
        )
        rc, _, prune_err = await restic.restic_prune(
            repo_path, prune_password, prune_timeout, run_id=run_id
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Prune"
        ):
            return

        if rc == 0:
            logger.info("job_id=%s run_id=%s step=prune status=passed", job_id, run_id)
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.success,
                prune_status=PruneStatus.passed,
                check_status=CheckStatus.skipped,
            )
        else:
            logger.warning(
                "job_id=%s run_id=%s step=prune status=failed rc=%s reason=%s",
                job_id,
                run_id,
                rc,
                run_output.failure_slug(rc),
            )
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.failed,
                prune_status=PruneStatus.failed,
                prune_error_output=run_output.format_step_error(
                    "Prune", rc, prune_err, command="prune"
                ),
                check_status=CheckStatus.skipped,
            )

    except Exception as exc:
        logger.exception(
            "job_id=%s run_id=%s prune_runner_crashed error=%r", job_id, run_id, exc
        )
        await run_records.crash(
            factory,
            run_id,
            prune_status=PruneStatus.failed,
            prune_error_output=run_records.crash_message("Prune", exc),
            check_status=CheckStatus.skipped,
        )
    finally:
        destination_usage.invalidate(job.destination_label)
        await run_records.trim_history(factory, str(job_id))
        logger.info("job_id=%s run_id=%s prune_completed", job_id, run_id)


# ── The integrity-check pipeline ─────────────────────────────────────────────


async def run_check(
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    check_mode: str,
    subset_percent: int | None,
    timeout_hours: int | None,
) -> None:
    """Execute `restic check` for a job's repo and finalize the run row."""
    factory = _session_factory()

    async with factory() as s:
        job: BackupJob | None = await s.get(BackupJob, str(job_id))

    if not job:
        logger.warning("run_check job_id=%s not found in database", job_id)
        return

    logger.info("job_id=%s run_id=%s check_started mode=%s", job_id, run_id, check_mode)

    try:
        settings: RunSettings = await RunSettings.load(factory)
        notifier: RunNotifier = settings.notifier(
            job.name, factory=factory, run_path=f"/runs/{run_id}"
        )

        hours: int = (
            timeout_hours
            or job.check_timeout_hours
            or settings.default_job_timeout_hours
        )
        check_timeout: int = hours * 3600
        repo_path: str = repository.build_repo_path(job.destination_label, job.name)

        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Verification"
        ):
            return

        if not await fs.run_probe(
            check_destination_mount_file_exists, job.destination_label, default=False
        ):
            await _fail_missing_destination_sentinel(
                factory, notifier, job, run_id, kind_label="Verification"
            )
            return

        await notifier.verification_started(check_mode)

        check_password = open_secret(
            job.restic_password, config_module.settings.bg_secret_key
        )
        rc, _, check_err = await restic.restic_check(
            repo_path,
            check_password,
            check_mode,
            subset_percent,
            check_timeout,
            run_id=run_id,
        )
        if await _finalize_if_canceled(
            factory, notifier, run_id, job_id=job_id, kind_label="Verification"
        ):
            return

        if rc == 0:
            logger.info(
                "job_id=%s run_id=%s step=integrity_check status=passed", job_id, run_id
            )
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.success,
                check_status=CheckStatus.passed,
                prune_status=PruneStatus.skipped,
            )
        else:
            logger.warning(
                "job_id=%s run_id=%s step=integrity_check status=failed rc=%s "
                "reason=%s",
                job_id,
                run_id,
                rc,
                run_output.failure_slug(rc),
            )
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.failed,
                check_status=CheckStatus.failed,
                check_error_output=run_output.format_step_error(
                    "Integrity check", rc, check_err, command="check"
                ),
                prune_status=PruneStatus.skipped,
            )

        await notifier.verification_finished(passed=rc == 0)

    except Exception as exc:
        logger.exception(
            "job_id=%s run_id=%s check_runner_crashed error=%r", job_id, run_id, exc
        )
        await run_records.crash(
            factory,
            run_id,
            check_status=CheckStatus.failed,
            check_error_output=run_records.crash_message("Check", exc),
            prune_status=PruneStatus.skipped,
        )
    finally:
        destination_usage.invalidate(job.destination_label)
        await run_records.trim_history(factory, str(job_id))
        logger.info("job_id=%s run_id=%s check_completed", job_id, run_id)
