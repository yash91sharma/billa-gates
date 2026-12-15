"""Per-job critical section every run trigger passes through.

All triggers (schedule, Run Now, Prune, Check) acquire the per-job asyncio.Lock
and perform a dual overlap check (`active_jobs` in memory + `status=running` DB
row) before creating a run row and spawning a tracked background task.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.tasks import create_tracked_task
from app.db.models import (
    BackupJob,
    BackupRun,
    RunKind,
    RunReason,
    RunStatus,
    TriggeredBy,
)
from app.services import process_registry, run_records
from app.services.run_records import SessionFactory

logger = get_logger(__name__)

active_jobs: set[uuid.UUID] = set()
job_locks: dict[uuid.UUID, asyncio.Lock] = {}

Pipeline = Callable[[uuid.UUID], Awaitable[Any]]


def job_lock(job_id: uuid.UUID) -> asyncio.Lock:
    """Return the per-job asyncio lock, creating it on first access.

    Not ``setdefault(job_id, asyncio.Lock())``: that builds a throwaway Lock on
    every call, including the ones for a job that already has one.
    """
    lock = job_locks.get(job_id)
    if lock is None:
        lock = job_locks[job_id] = asyncio.Lock()
    return lock


async def is_job_running(session: AsyncSession, job_id: uuid.UUID) -> bool:
    """True when `job_id` has an active in-memory run or a `status=running` row."""
    if job_id in active_jobs:
        return True
    result = await session.execute(
        select(BackupRun.id)
        .where(
            BackupRun.job_id == str(job_id),
            BackupRun.status == RunStatus.running,
        )
        .limit(1)
    )
    return result.first() is not None


async def _run_and_release(
    job_id: uuid.UUID, run_id: uuid.UUID, pipeline: Pipeline
) -> None:
    try:
        await pipeline(run_id)
    finally:
        active_jobs.discard(job_id)
        process_registry.clear_canceled(run_id)


async def dispatch(
    factory: SessionFactory,
    job_id: uuid.UUID,
    *,
    kind: RunKind,
    triggered_by: TriggeredBy,
    pipeline: Pipeline,
    log_label: str,
) -> str | None:
    """Start a run or record a `skipped/overlapping_run` row. None if job missing."""
    async with job_lock(job_id):
        # The existence check belongs inside the lock: DELETE takes the same
        # one, so a trigger queued behind it would otherwise insert a run for a
        # job that is gone — an IntegrityError instead of a no-op.
        async with factory() as s:
            job: BackupJob | None = await s.get(BackupJob, str(job_id))
            if not job:
                logger.warning("%s job_id=%s not_found", log_label, job_id)
                return None
            running = await is_job_running(s, job_id)

        if running:
            skipped_id = await run_records.create_skipped(
                factory,
                str(job_id),
                kind=kind,
                triggered_by=triggered_by,
                reason=RunReason.overlapping_run,
            )
            logger.info(
                "%s job_id=%s run_id=%s triggered_by=%s status=skipped "
                "reason=overlapping_run",
                log_label,
                job_id,
                skipped_id,
                triggered_by.value,
            )
            return skipped_id

        run_id_str = await run_records.create_running(
            factory, str(job_id), kind=kind, triggered_by=triggered_by
        )
        active_jobs.add(job_id)
        logger.info(
            "%s job_id=%s run_id=%s triggered_by=%s status=dispatched",
            log_label,
            job_id,
            run_id_str,
            triggered_by.value,
        )

    try:
        create_tracked_task(_run_and_release(job_id, uuid.UUID(run_id_str), pipeline))
    except BaseException:
        active_jobs.discard(job_id)
        raise
    return run_id_str
