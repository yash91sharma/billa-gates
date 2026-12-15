"""The BackupRun row state machine — every write to a run record.

Invariants enforced for every finished run:
- `finished_at` and `duration_seconds` are always set;
- `prune_status` and `check_status` are never left NULL (UI polls while NULL);
- `cancel()` unconditionally overrides an interrupted step's failure.
"""

import traceback
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy import update as sa_update
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.logging import get_logger, log_call
from app.core.time import to_utc_naive, utcnow_aware
from app.db.models import (
    AppSettings,
    BackupRun,
    CheckStatus,
    PruneStatus,
    RunKind,
    RunReason,
    RunStatus,
    TriggeredBy,
)

logger = get_logger(__name__)

SessionFactory = async_sessionmaker[AsyncSession]

DEFAULT_KEEP_LAST_RUNS: int = 100


def session_factory(engine: AsyncEngine | Engine | Any) -> SessionFactory:
    """Build pipeline session factory (`expire_on_commit=False` is load-bearing)."""
    return async_sessionmaker(engine, expire_on_commit=False)


def _duration_since(started_at: datetime, now: datetime) -> int:
    return max(0, int((to_utc_naive(now) - to_utc_naive(started_at)).total_seconds()))


def _close_run(
    run: BackupRun, now: datetime, *, duration_seconds: int | None = None
) -> None:
    """Stamp closing timestamps and fill any unset step statuses with `skipped`."""
    run.finished_at = now
    run.duration_seconds = (
        duration_seconds
        if duration_seconds is not None
        else _duration_since(run.started_at, now)
    )
    if not run.prune_status:
        run.prune_status = PruneStatus.skipped
    if not run.check_status:
        run.check_status = CheckStatus.skipped


@log_call
async def create_running(
    factory: SessionFactory,
    job_id: str,
    *,
    kind: RunKind,
    triggered_by: TriggeredBy,
) -> str:
    """Insert an open `status=running` row and return its ID."""
    run = BackupRun(
        id=str(uuid.uuid4()),
        job_id=job_id,
        kind=kind,
        status=RunStatus.running,
        started_at=utcnow_aware(),
        triggered_by=triggered_by,
    )
    async with factory() as s:
        s.add(run)
        await s.commit()
    return run.id


@log_call
async def create_skipped(
    factory: SessionFactory,
    job_id: str,
    *,
    kind: RunKind,
    triggered_by: TriggeredBy,
    reason: RunReason,
) -> str:
    """Insert a terminal `status=skipped` audit row and return its ID."""
    now = utcnow_aware()
    run = BackupRun(
        id=str(uuid.uuid4()),
        job_id=job_id,
        kind=kind,
        status=RunStatus.skipped,
        reason=reason,
        started_at=now,
        finished_at=now,
        triggered_by=triggered_by,
        prune_status=PruneStatus.skipped,
        check_status=CheckStatus.skipped,
    )
    async with factory() as s:
        s.add(run)
        await s.commit()
    return run.id


async def update(
    factory: SessionFactory, run_id: uuid.UUID | str, **columns: Any
) -> None:
    """Update columns on an open run row via direct SQL UPDATE (no full-row SELECT).

    Not `@log_call`-decorated: called every 15s with up to 256 KiB of output.
    """
    if not columns:
        return
    async with factory() as s:
        result = await s.execute(
            sa_update(BackupRun).where(BackupRun.id == str(run_id)).values(**columns)
        )
        await s.commit()
        if (result.rowcount or 0) == 0:
            logger.warning("run_id=%s update_skipped reason=row_not_found", run_id)


@log_call
async def finalize(
    factory: SessionFactory,
    run_id: uuid.UUID | str,
    *,
    status: RunStatus | None = None,
    only_if_running: bool = False,
    duration_seconds: int | None = None,
    **columns: Any,
) -> BackupRun | None:
    """Close a run row and return the detached instance."""
    now = utcnow_aware()
    async with factory() as s:
        run: BackupRun | None = await s.get(BackupRun, str(run_id))
        if run is None:
            logger.warning("run_id=%s finalize_skipped reason=row_not_found", run_id)
            return None

        for column, value in columns.items():
            setattr(run, column, value)
        if status is not None and (
            not only_if_running or run.status == RunStatus.running
        ):
            run.status = status

        _close_run(run, now, duration_seconds=duration_seconds)
        await s.commit()
        return run


@log_call
async def cancel(factory: SessionFactory, run_id: uuid.UUID | str) -> BackupRun | None:
    """Unconditionally finalize a run as `canceled/user_canceled`."""
    now = utcnow_aware()
    async with factory() as s:
        run: BackupRun | None = await s.get(BackupRun, str(run_id))
        if run is None:
            logger.warning("run_id=%s cancel_skipped reason=row_not_found", run_id)
            return None

        run.status = RunStatus.canceled
        run.reason = RunReason.user_canceled
        _close_run(run, now)
        if not run.error_output:
            run.error_output = "Canceled by user."
        await s.commit()
        return run


def crash_message(label: str, exc: BaseException) -> str:
    """Format an unhandled pipeline crash with its active traceback."""
    return f"{label} runner crashed: {exc!r}\n\n{traceback.format_exc()}"


@log_call
async def crash(
    factory: SessionFactory, run_id: uuid.UUID | str, **columns: Any
) -> None:
    """Best-effort close of a row stranded at `running` by an unhandled exception."""
    try:
        now = utcnow_aware()
        async with factory() as s:
            run: BackupRun | None = await s.get(BackupRun, str(run_id))
            if run is None or run.status != RunStatus.running:
                return
            for column, value in columns.items():
                setattr(run, column, value)
            run.status = RunStatus.failed
            _close_run(run, now)
            await s.commit()
    except Exception as recovery_exc:
        logger.error("run_id=%s crash_recovery_failed error=%r", run_id, recovery_exc)


@log_call
async def trim_history(
    factory: SessionFactory, job_id: str, *, keep_run_id: str | None = None
) -> None:
    """Delete oldest `backup_runs` rows beyond `AppSettings.keep_last_runs`.

    `keep_run_id` is never deleted: it is the run whose pipeline is trimming.
    Every schedule tick during a long run records a `skipped` row that starts
    later, so by `started_at` the finishing run can fall past the limit — and
    its completion push has just linked to it.
    """
    async with factory() as s:
        settings: AppSettings | None = await s.get(AppSettings, 1)
        keep_n = settings.keep_last_runs if settings else DEFAULT_KEEP_LAST_RUNS

        excess = list(
            (
                await s.execute(
                    select(BackupRun.id)
                    .where(BackupRun.job_id == job_id)
                    .order_by(BackupRun.started_at.desc())
                    .offset(keep_n)
                )
            )
            .scalars()
            .all()
        )
        if keep_run_id is not None:
            excess = [run_id for run_id in excess if run_id != keep_run_id]
        if not excess:
            return
        for start in range(0, len(excess), 500):
            batch = excess[start : start + 500]
            await s.execute(delete(BackupRun).where(BackupRun.id.in_(batch)))
        await s.commit()
        logger.info(
            "job_id=%s trimmed_runs deleted=%d kept=%d", job_id, len(excess), keep_n
        )
