"""The three run pipelines: backup, prune, and integrity check.

Shared machinery lives in `run_dispatch`, `run_records`, `run_notifications`,
and `run_output`. This module owns mount sentinels, job option builders (shared
with `job_commands.py`), and the three pipeline flows.
"""

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar, cast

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
from app.services.restic import BackupOptions, RetentionOptions

# Re-exported for API/scheduler/tests; never rebind these module globals.
from app.services.run_dispatch import active_jobs, job_locks  # noqa: F401
from app.services.run_notifications import RunNotifier, RunSettings
from app.services.run_output import RETENTION_SKIPPED_PARTIAL_NOTE

logger = get_logger(__name__)

T = TypeVar("T")

SOURCES_ROOT: str = "/sources"
DESTINATIONS_ROOT: str = "/destinations"
SENTINEL_FILENAME: str = ".billa_gates_check"

RESTIC_RC_REPO_NOT_FOUND: int = repository.RESTIC_RC_REPO_NOT_FOUND
RESTIC_RC_LOCK_FAILED: int = repository.RESTIC_RC_LOCK_FAILED
RESTIC_RC_WRONG_PASSWORD: int = repository.RESTIC_RC_WRONG_PASSWORD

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


def _session_factory() -> async_sessionmaker[AsyncSession]:
    """Read `engine` at call time so tests can patch `backup_runner.engine`."""
    return run_records.session_factory(engine)


# ── Mount sentinels & job option builders ────────────────────────────────────


@log_call
def build_source_path(source_label: str) -> str:
    """Return `/sources/<source_label>`."""
    return os.path.join(SOURCES_ROOT, source_label)


@log_call
def check_mount_file_exists(source_label: str) -> bool:
    """Verify the source mount contains `.billa_gates_check`."""
    return os.path.exists(
        os.path.join(build_source_path(source_label), SENTINEL_FILENAME)
    )


@log_call
def check_destination_mount_file_exists(destination_label: str) -> bool:
    """Verify the destination mount contains `.billa_gates_check`."""
    return os.path.exists(
        os.path.join(DESTINATIONS_ROOT, destination_label, SENTINEL_FILENAME)
    )


def _destination_sentinel_error(destination_label: str) -> str:
    return (
        f"Destination mount check failed: '.billa_gates_check' file was not "
        f"found at the root of the destination mount "
        f"'/destinations/{destination_label}' (or the mount did not respond "
        f"within the probe timeout)."
    )


def _pick_non_none(job: BackupJob, fields: tuple[str, ...]) -> dict[str, Any]:
    return {
        field: value for field in fields if (value := getattr(job, field)) is not None
    }


@log_call
def build_backup_kwargs(job: BackupJob) -> BackupOptions:
    """Extract non-None `restic backup` option kwargs from `job`."""
    return cast(BackupOptions, _pick_non_none(job, BACKUP_OPTION_FIELDS))


@log_call
def build_retention_kwargs(job: BackupJob) -> RetentionOptions:
    """Extract non-None `restic forget` retention kwargs from `job`."""
    return cast(RetentionOptions, _pick_non_none(job, RETENTION_FIELDS))


# ── Shared pipeline context & lifecycle ──────────────────────────────────────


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


@dataclass
class _RunContext:
    """Per-run execution context shared across steps of one pipeline."""

    factory: run_records.SessionFactory
    job: BackupJob
    job_id: uuid.UUID
    run_id: uuid.UUID
    settings: RunSettings
    notifier: RunNotifier
    repo_path: str
    kind_label: str
    password: str = ""

    @property
    def metadata_timeout(self) -> int:
        return self.settings.metadata_timeout_seconds

    def decrypt_password(self) -> str:
        self.password = open_secret(
            self.job.restic_password, config_module.settings.bg_secret_key
        )
        return self.password

    async def check_canceled(self) -> bool:
        """Finalize as canceled if the user clicked Stop; return True to abort."""
        if not process_registry.is_canceled(self.run_id):
            return False
        run = await run_records.cancel(self.factory, self.run_id)
        await self.notifier.canceled(
            run.duration_seconds if run else 0, kind_label=self.kind_label
        )
        process_registry.clear_canceled(self.run_id)
        logger.info(
            "job_id=%s run_id=%s status=canceled reason=user_canceled",
            self.job_id,
            self.run_id,
        )
        return True

    async def abort_preflight(
        self, message: str, *, fallback: str = "Unknown error"
    ) -> None:
        """Fail before any snapshot could be written (duration=0)."""
        await run_records.finalize(
            self.factory,
            self.run_id,
            status=RunStatus.failed,
            error_output=message,
            duration_seconds=0,
        )
        await self.notifier.failed(message, fallback=fallback)

    async def verify_destination_sentinel(
        self, *, duration_seconds: int | None = None
    ) -> bool:
        """Probe destination sentinel; finalize as failed and return False if absent."""
        if await fs.run_probe(
            check_destination_mount_file_exists,
            self.job.destination_label,
            default=False,
        ):
            return True
        error_msg = _destination_sentinel_error(self.job.destination_label)
        logger.error(
            "job_id=%s run_id=%s step=verify_mount "
            "error=destination_mount_check_failed destination_label=%s",
            self.job_id,
            self.run_id,
            self.job.destination_label,
        )
        await run_records.finalize(
            self.factory,
            self.run_id,
            status=RunStatus.failed,
            error_output=error_msg,
            duration_seconds=duration_seconds,
        )
        await self.notifier.failed(error_msg, kind_label=self.kind_label)
        return False

    async def attempt_stale_unlock(self, step: str) -> None:
        """Best-effort stale lock removal before a single rc=11 retry."""
        try:
            await restic.restic_unlock(
                self.repo_path,
                self.password,
                self.metadata_timeout,
                run_id=self.run_id,
            )
        except Exception as exc:
            logger.warning(
                "job_id=%s run_id=%s step=%s unlock_exception error=%r",
                self.job_id,
                self.run_id,
                step,
                exc,
            )

    async def with_stale_lock_retry(
        self,
        invoke: Callable[[], Awaitable[T]],
        get_rc: Callable[[T], int],
        *,
        step: str,
        unlock_step: str,
    ) -> T | None:
        """Invoke a restic step with a single rc=11 unlock+retry and cancel checks."""
        result = await invoke()
        if await self.check_canceled():
            return None
        if get_rc(result) == RESTIC_RC_LOCK_FAILED:
            logger.warning(
                "job_id=%s run_id=%s step=%s rc=11 stale_lock_suspected "
                "attempting_unlock_and_retry",
                self.job_id,
                self.run_id,
                step,
            )
            await self.attempt_stale_unlock(unlock_step)
            if await self.check_canceled():
                return None
            result = await invoke()
            if await self.check_canceled():
                return None
        return result


async def _run_pipeline(
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    kind: str,
    start_extra: str = "",
    body: Callable[[run_records.SessionFactory, BackupJob], Awaitable[None]],
    crash_columns: Callable[[Exception], dict[str, Any]],
) -> None:
    """Shared outer lifecycle for backup, prune, and check pipelines."""
    factory = _session_factory()
    async with factory() as s:
        job: BackupJob | None = await s.get(BackupJob, str(job_id))
    if not job:
        prefix = "" if kind == "backup" else f"run_{kind} "
        logger.warning("%sjob_id=%s not found in database", prefix, job_id)
        return

    suffix = f" {start_extra}" if start_extra else ""
    logger.info("job_id=%s run_id=%s %s_started%s", job_id, run_id, kind, suffix)
    try:
        await body(factory, job)
    except Exception as exc:
        logger.exception(
            "job_id=%s run_id=%s %s_runner_crashed error=%r", job_id, run_id, kind, exc
        )
        await run_records.crash(factory, run_id, **crash_columns(exc))
    finally:
        destination_usage.invalidate(job.destination_label)
        await run_records.trim_history(factory, str(job_id), keep_run_id=str(run_id))
        logger.info("job_id=%s run_id=%s %s_completed", job_id, run_id, kind)


async def _build_context(
    factory: run_records.SessionFactory,
    job: BackupJob,
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    kind_label: str,
    password: str = "",
) -> _RunContext:
    settings = await RunSettings.load(factory)
    return _RunContext(
        factory=factory,
        job=job,
        job_id=job_id,
        run_id=run_id,
        settings=settings,
        notifier=settings.notifier(
            job.name, factory=factory, run_path=f"/runs/{run_id}"
        ),
        repo_path=repository.build_repo_path(job.destination_label, job.name),
        kind_label=kind_label,
        password=password,
    )


# ── Triggers ─────────────────────────────────────────────────────────────────


async def trigger_run(
    job_id: uuid.UUID, triggered_by: TriggeredBy = TriggeredBy.scheduler
) -> str | None:
    """Start a backup run (entry point for scheduler and API)."""
    return await run_dispatch.dispatch(
        _session_factory(),
        job_id,
        kind=RunKind.backup,
        triggered_by=triggered_by,
        pipeline=lambda run_id: run_backup(job_id, run_id),
        log_label="trigger_run",
    )


async def trigger_prune(
    job_id: uuid.UUID, triggered_by: TriggeredBy = TriggeredBy.manual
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


async def _verify_backup_mounts(ctx: _RunContext) -> str | None:
    """Verify source and destination sentinels; return `source_path` or None."""
    logger.debug("job_id=%s run_id=%s step=verify_mount", ctx.job_id, ctx.run_id)
    source_path = build_source_path(ctx.job.source_label)
    if not await fs.run_probe(
        check_mount_file_exists, ctx.job.source_label, default=False
    ):
        logger.error(
            "job_id=%s run_id=%s step=verify_mount error=mount_check_failed "
            "source_label=%s",
            ctx.job_id,
            ctx.run_id,
            ctx.job.source_label,
        )
        await ctx.abort_preflight(
            f"Mount check failed: '.billa_gates_check' file was not found "
            f"at the root of the backup source '{source_path}' "
            f"(or the mount did not respond within the probe timeout)."
        )
        return None
    if not await ctx.verify_destination_sentinel(duration_seconds=0):
        return None
    return source_path


async def _check_repo_init(ctx: _RunContext) -> bool:
    """Verify repo reachability & password via `restic cat config`."""
    logger.debug(
        "job_id=%s run_id=%s step=init_check repo_path=%s",
        ctx.job_id,
        ctx.run_id,
        ctx.repo_path,
    )

    async def _fail(message: str, *, log_tag: str) -> bool:
        logger.error(
            "job_id=%s run_id=%s step=init_check error=%s",
            ctx.job_id,
            ctx.run_id,
            log_tag,
        )
        await ctx.abort_preflight(message, fallback="Unknown error during init check")
        return False

    res = await ctx.with_stale_lock_retry(
        lambda: restic.restic_cat_config(
            ctx.repo_path, ctx.password, ctx.metadata_timeout, run_id=ctx.run_id
        ),
        lambda r: r[0],
        step="init_check",
        unlock_step="init_check",
    )
    if res is None:
        return False
    rc, _, stderr = res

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
            f"Repository not found at '{ctx.repo_path}' (restic exit code 10). "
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


async def _run_auto_unlock(ctx: _RunContext) -> None:
    """Clear stale locks before backup when auto_unlock is enabled (non-fatal)."""
    try:
        rc, _, err = await restic.restic_unlock(
            ctx.repo_path, ctx.password, ctx.metadata_timeout, run_id=ctx.run_id
        )
        if rc == 0:
            logger.info(
                "job_id=%s run_id=%s step=auto_unlock status=ok", ctx.job_id, ctx.run_id
            )
        else:
            logger.warning(
                "job_id=%s run_id=%s step=auto_unlock status=nonzero rc=%s error=%r",
                ctx.job_id,
                ctx.run_id,
                rc,
                err,
            )
    except Exception as exc:
        logger.warning(
            "job_id=%s run_id=%s step=auto_unlock status=exception error=%r",
            ctx.job_id,
            ctx.run_id,
            exc,
        )


async def _lookup_parent_snapshot(ctx: _RunContext) -> tuple[bool, str | None]:
    """Resolve the newest snapshot ID for `--parent`, recording failure on error."""
    try:
        parent_id = await restic.restic_latest_snapshot_id(
            ctx.repo_path,
            ctx.password,
            timeout_seconds=ctx.metadata_timeout,
            run_id=ctx.run_id,
        )
        logger.info(
            "job_id=%s run_id=%s step=parent_lookup parent_snapshot_id=%s",
            ctx.job_id,
            ctx.run_id,
            parent_id,
        )
        return True, parent_id
    except restic.ResticError as exc:
        logger.error(
            "job_id=%s run_id=%s step=parent_lookup status=failed error=%r",
            ctx.job_id,
            ctx.run_id,
            exc,
        )
        await run_records.update(
            ctx.factory,
            ctx.run_id,
            status=RunStatus.failed,
            error_output=f"Could not read the snapshot list: {exc}",
        )
        return False, None


async def _execute_backup_step(
    ctx: _RunContext,
    source_path: str,
    parent_snapshot_id: str | None,
    timeout_hours: int,
) -> BackupStepOutcome | None:
    """Run `restic backup` (with single rc=11 unlock+retry). None if canceled."""
    timeout_seconds = timeout_hours * 3600

    async def _persist_output_snapshot(output_text: str) -> None:
        await run_records.update(ctx.factory, ctx.run_id, backup_output=output_text)

    logger.info(
        "job_id=%s run_id=%s step=backup_execution source_path=%s timeout_seconds=%s",
        ctx.job_id,
        ctx.run_id,
        source_path,
        timeout_seconds,
    )
    backup_kwargs = build_backup_kwargs(ctx.job)
    outcome = BackupStepOutcome()

    try:
        res = await ctx.with_stale_lock_retry(
            lambda: restic.restic_backup(
                ctx.repo_path,
                ctx.password,
                source_path,
                timeout_seconds,
                parent_snapshot_id=parent_snapshot_id,
                run_id=ctx.run_id,
                on_output=_persist_output_snapshot,
                **backup_kwargs,
            ),
            lambda r: r[0],
            step="backup_execution",
            unlock_step="lock_retry",
        )
        if res is None:
            return None
        rc, stdout, stderr, summary = res
        outcome.stdout = stdout
        outcome.summary = summary

        if rc == 0:
            outcome.backup_success = True
            scan_errors = run_output.extract_failed_items(stderr)
            outcome.scan_error_count = len(scan_errors)
            logger.info(
                "job_id=%s run_id=%s step=backup_execution status=success "
                "scan_errors=%d",
                ctx.job_id,
                ctx.run_id,
                outcome.scan_error_count,
            )
            if scan_errors:
                outcome.scan_errors_found = True
                logger.warning(
                    "job_id=%s run_id=%s step=backup_execution rc=0 "
                    "scan_errors_swallowed count=%d first=%s",
                    ctx.job_id,
                    ctx.run_id,
                    outcome.scan_error_count,
                    scan_errors[:3],
                )
                await run_records.update(
                    ctx.factory,
                    ctx.run_id,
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
                ctx.job_id,
                ctx.run_id,
                outcome.failed_item_count,
                failed_items[:3],
            )
            await run_records.update(
                ctx.factory,
                ctx.run_id,
                error_output=run_output.format_partial_backup_error(
                    failed_items, stderr
                ),
            )
        else:
            logger.error(
                "job_id=%s run_id=%s step=backup_execution status=failed rc=%s "
                "reason=%s",
                ctx.job_id,
                ctx.run_id,
                rc,
                run_output.failure_slug(rc),
            )
            json_errors = run_output.extract_failed_items(stderr, stdout)
            await run_records.update(
                ctx.factory,
                ctx.run_id,
                status=RunStatus.failed,
                error_output=run_output.format_backup_error(rc, json_errors, stderr),
            )
    except asyncio.TimeoutError:
        logger.error(
            "job_id=%s run_id=%s step=backup_execution error=timeout timeout_hours=%d",
            ctx.job_id,
            ctx.run_id,
            timeout_hours,
        )
        await run_records.update(
            ctx.factory,
            ctx.run_id,
            status=RunStatus.failed,
            error_output=f"Backup timed out after {timeout_hours} hours",
        )

    return outcome


async def _record_backup_stats(ctx: _RunContext, outcome: BackupStepOutcome) -> None:
    stats: dict[str, Any] = {
        "backup_output": run_output.filter_backup_output(outcome.stdout)
    }
    if outcome.summary:
        s = outcome.summary
        stats.update(
            files_new=s.get("files_new"),
            files_changed=s.get("files_changed"),
            files_unmodified=s.get("files_unmodified"),
            dirs_new=s.get("dirs_new"),
            dirs_changed=s.get("dirs_changed"),
            dirs_unmodified=s.get("dirs_unmodified"),
            data_added_bytes=s.get("data_added"),
            data_added_packed_bytes=s.get("data_added_packed"),
            total_bytes_processed=s.get("total_bytes_processed"),
            snapshot_id=s.get("snapshot_id"),
        )
    await run_records.update(ctx.factory, ctx.run_id, **stats)


async def _apply_retention_step(
    ctx: _RunContext, timeout_seconds: int, *, backup_warning: bool
) -> tuple[bool, bool] | None:
    """Run `restic forget` when configured; return `(failed, skipped_partial)`."""
    logger.debug("job_id=%s run_id=%s step=forget", ctx.job_id, ctx.run_id)
    retention_kwargs = build_retention_kwargs(ctx.job)

    if retention_kwargs and backup_warning:
        logger.warning(
            "job_id=%s run_id=%s step=forget skipped reason=partial_backup",
            ctx.job_id,
            ctx.run_id,
        )
        await run_records.update(
            ctx.factory,
            ctx.run_id,
            prune_status=PruneStatus.skipped,
            prune_error_output=RETENTION_SKIPPED_PARTIAL_NOTE,
        )
        return False, True

    if not retention_kwargs:
        logger.info(
            "job_id=%s run_id=%s step=forget skipped reason=no_retention",
            ctx.job_id,
            ctx.run_id,
        )
        await run_records.update(
            ctx.factory, ctx.run_id, prune_status=PruneStatus.skipped
        )
        return False, False

    logger.info(
        "job_id=%s run_id=%s step=forget applying_retention", ctx.job_id, ctx.run_id
    )
    rc, _, forget_err = await restic.restic_forget(
        ctx.repo_path,
        ctx.password,
        timeout_seconds,
        run_id=ctx.run_id,
        **retention_kwargs,
    )
    if await ctx.check_canceled():
        return None

    if rc == 0:
        await run_records.update(
            ctx.factory, ctx.run_id, prune_status=PruneStatus.passed
        )
        logger.info(
            "job_id=%s run_id=%s step=forget status=passed", ctx.job_id, ctx.run_id
        )
        return False, False

    await run_records.update(
        ctx.factory,
        ctx.run_id,
        prune_status=PruneStatus.failed,
        prune_error_output=run_output.format_step_error(
            "Retention (restic forget)", rc, forget_err, command="forget"
        ),
    )
    logger.warning(
        "job_id=%s run_id=%s step=forget status=failed rc=%s reason=%s",
        ctx.job_id,
        ctx.run_id,
        rc,
        run_output.failure_slug(rc),
    )
    return True, False


async def _send_completion_notification(
    notifier: RunNotifier,
    final_run: BackupRun,
    outcome: BackupStepOutcome,
    *,
    retention_failed: bool,
    retention_skipped_partial: bool,
) -> None:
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


# ── The three pipelines ──────────────────────────────────────────────────────


async def run_backup(job_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """Execute the backup lifecycle against a pre-created `running` BackupRun row."""

    async def _body(factory: run_records.SessionFactory, job: BackupJob) -> None:
        logger.debug("job_id=%s run_id=%s step=validate_password", job_id, run_id)
        job_password = open_secret(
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

        ctx = await _build_context(
            factory, job, job_id, run_id, kind_label="Backup", password=job_password
        )

        source_path = await _verify_backup_mounts(ctx)
        if source_path is None:
            return

        logger.debug("job_id=%s run_id=%s step=start_notification", job_id, run_id)
        await ctx.notifier.backup_started(job.source_label, job.destination_label)

        if not await _check_repo_init(ctx):
            return

        if ctx.settings.auto_unlock:
            await _run_auto_unlock(ctx)
        if await ctx.check_canceled():
            return

        timeout_hours = job.timeout_hours or ctx.settings.default_job_timeout_hours
        parent_ok, parent_snapshot_id = await _lookup_parent_snapshot(ctx)
        if await ctx.check_canceled():
            return

        outcome = BackupStepOutcome()
        if parent_ok:
            executed = await _execute_backup_step(
                ctx, source_path, parent_snapshot_id, timeout_hours
            )
            if executed is None:
                return
            outcome = executed

        retention_failed = False
        retention_skipped_partial = False
        if outcome.backup_success:
            await _record_backup_stats(ctx, outcome)
            retention_result = await _apply_retention_step(
                ctx, timeout_hours * 3600, backup_warning=outcome.backup_warning
            )
            if retention_result is None:
                return
            retention_failed, retention_skipped_partial = retention_result
            snapshot_listing.invalidate(ctx.repo_path)

        has_warning = (
            outcome.backup_warning or retention_failed or outcome.scan_errors_found
        )
        final_run = await run_records.finalize(
            factory,
            run_id,
            status=RunStatus.warning if has_warning else RunStatus.success,
            only_if_running=True,
        )
        if final_run:
            await _send_completion_notification(
                ctx.notifier,
                final_run,
                outcome,
                retention_failed=retention_failed,
                retention_skipped_partial=retention_skipped_partial,
            )

    await _run_pipeline(
        job_id,
        run_id,
        kind="backup",
        body=_body,
        crash_columns=lambda exc: {
            "error_output": run_records.crash_message("Backup", exc)
        },
    )


async def run_prune(job_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """Execute `restic prune` for a job's repo and finalize the run row."""

    async def _body(factory: run_records.SessionFactory, job: BackupJob) -> None:
        ctx = await _build_context(factory, job, job_id, run_id, kind_label="Prune")
        if await ctx.check_canceled() or not await ctx.verify_destination_sentinel():
            return

        prune_timeout = (
            job.timeout_hours or ctx.settings.default_job_timeout_hours
        ) * 3600
        rc, prune_stdout, prune_err = await restic.restic_prune(
            ctx.repo_path, ctx.decrypt_password(), prune_timeout, run_id=run_id
        )
        if await ctx.check_canceled():
            return

        if rc == 0:
            summary = restic.parse_prune_summary(prune_stdout)
            if summary is None and prune_stdout.strip():
                logger.warning(
                    "job_id=%s run_id=%s step=prune summary_unparseable",
                    job_id,
                    run_id,
                )
            logger.info(
                "job_id=%s run_id=%s step=prune status=passed "
                "bytes_freed=%s bytes_remaining=%s",
                job_id,
                run_id,
                summary["prune_bytes_freed"] if summary else None,
                summary["prune_bytes_remaining"] if summary else None,
            )
            await run_records.finalize(
                factory,
                run_id,
                status=RunStatus.success,
                prune_status=PruneStatus.passed,
                check_status=CheckStatus.skipped,
                **(summary or {}),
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

    await _run_pipeline(
        job_id,
        run_id,
        kind="prune",
        body=_body,
        crash_columns=lambda exc: {
            "prune_status": PruneStatus.failed,
            "prune_error_output": run_records.crash_message("Prune", exc),
            "check_status": CheckStatus.skipped,
        },
    )


async def run_check(
    job_id: uuid.UUID,
    run_id: uuid.UUID,
    check_mode: str,
    subset_percent: int | None,
    timeout_hours: int | None,
) -> None:
    """Execute `restic check` for a job's repo and finalize the run row."""

    async def _body(factory: run_records.SessionFactory, job: BackupJob) -> None:
        ctx = await _build_context(
            factory, job, job_id, run_id, kind_label="Verification"
        )
        if await ctx.check_canceled() or not await ctx.verify_destination_sentinel():
            return

        hours = (
            timeout_hours
            or job.check_timeout_hours
            or ctx.settings.default_job_timeout_hours
        )
        await ctx.notifier.verification_started(check_mode)

        rc, _, check_err = await restic.restic_check(
            ctx.repo_path,
            ctx.decrypt_password(),
            check_mode,
            subset_percent,
            hours * 3600,
            run_id=run_id,
        )
        if await ctx.check_canceled():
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

        await ctx.notifier.verification_finished(passed=rc == 0)

    await _run_pipeline(
        job_id,
        run_id,
        kind="check",
        start_extra=f"mode={check_mode}",
        body=_body,
        crash_columns=lambda exc: {
            "check_status": CheckStatus.failed,
            "check_error_output": run_records.crash_message("Check", exc),
            "prune_status": PruneStatus.skipped,
        },
    )
