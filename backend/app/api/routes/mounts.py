"""FastAPI routes for mount discovery and destination rename.

SOURCES_ROOT and DESTINATIONS_ROOT are module-level constants so that tests
can patch them via 'app.api.routes.mounts.SOURCES_ROOT', etc.
"""

import os
import uuid
from contextlib import AsyncExitStack

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.mounts import (
    AffectedJob,
    DestinationUsage,
    DestinationUsageResponse,
    RenameDestinationRequest,
    RenameDestinationResult,
)
from app.core import fs
from app.core.logging import get_logger, log_call
from app.core.time import utcnow_naive
from app.db.models import BackupJob
from app.services import backup_runner, destination_usage, run_dispatch

logger = get_logger(__name__)

router = APIRouter(prefix="/mounts", tags=["mounts"])

# Default root paths for mounted sources and destinations.
SOURCES_ROOT = "/sources"
DESTINATIONS_ROOT = "/destinations"


@log_call
def _list_dirs(root: str) -> list[str]:
    """Return the names of all immediate subdirectories under root.

    Non-directory entries are silently filtered out.  Returns an empty list
    if the root directory does not exist.
    """
    try:
        with os.scandir(root) as it:
            return [entry.name for entry in it if entry.is_dir()]
    except FileNotFoundError:
        return []


# ── GET /api/mounts/sources ───────────────────────────────────────────────────


@router.get("/sources", response_model=list[str])
@log_call
async def list_sources() -> list[str]:
    """Return directory names found directly under SOURCES_ROOT.

    The scandir runs through fs.run_probe so a hung network mount can't
    freeze the event loop; a probe timeout yields an empty list.
    """
    return await fs.run_probe(_list_dirs, SOURCES_ROOT, default=[])


# ── GET /api/mounts/destinations ─────────────────────────────────────────────


@router.get("/destinations", response_model=list[str])
@log_call
async def list_destinations() -> list[str]:
    """Return directory names found directly under DESTINATIONS_ROOT.

    Probed like list_sources — a hung mount yields an empty list rather
    than a frozen event loop.
    """
    return await fs.run_probe(_list_dirs, DESTINATIONS_ROOT, default=[])


# ── GET /api/mounts/destinations/usage ───────────────────────────────────────


@router.get("/destinations/usage", response_model=DestinationUsageResponse)
@log_call
async def destination_usage_report(
    refresh: bool = Query(
        False,
        description=(
            "Re-read every destination instead of serving the cached "
            "measurement. Sent by the page's Refresh button."
        ),
    ),
    session: AsyncSession = Depends(get_session),
) -> DestinationUsageResponse:
    """Report capacity for every destination this install knows about.

    The label set is the union of two things, and the second half matters: the
    directories under DESTINATIONS_ROOT, **plus** every destination_label a job
    references. A drive whose directory has gone entirely would otherwise vanish
    from the one page whose job is to tell you about drives — it is listed as
    unavailable instead.

    Always 200, even when a destination is detached or hung: failure is carried
    per row (`available=false` plus a reason). This is deliberately unlike
    GET /api/jobs/{id}/snapshots, which 503s — there the whole response is one
    repository, whereas here one dead drive among four must cost one row.

    The sentinel checker is handed to the service rather than imported by it, so
    the marker-file path stays derived in the single place that owns it
    (backup_runner) and no import cycle is created.
    """
    labels = set(await fs.run_probe(_list_dirs, DESTINATIONS_ROOT, default=[]))

    result = await session.execute(select(BackupJob))
    jobs = result.scalars().all()
    job_names: dict[str, list[str]] = {}
    for job in jobs:
        job_names.setdefault(job.destination_label, []).append(job.name)
    labels |= set(job_names)

    measurements = await destination_usage.list_usage(
        labels,
        sentinel_check=backup_runner.check_destination_mount_file_exists,
        use_cache=not refresh,
    )

    destinations = [
        DestinationUsage(
            label=m.label,
            path=m.path,
            available=m.available,
            unavailable_reason=m.unavailable_reason,
            total_bytes=m.total_bytes,
            used_bytes=m.used_bytes,
            free_bytes=m.free_bytes,
            reserved_bytes=m.reserved_bytes,
            percent_used=m.percent_used,
            filesystem_id=m.filesystem_id,
            is_separate_mount=m.is_separate_mount,
            shares_filesystem_with=list(m.shares_filesystem_with),
            sentinel_present=m.sentinel_present,
            job_count=len(job_names.get(m.label, [])),
            job_names=sorted(job_names.get(m.label, [])),
            measured_at=m.measured_at,
        )
        for m in measurements
    ]

    return DestinationUsageResponse(
        # The stalest row's stamp: the page renders this as "as of …", and a
        # fresher one would misdate every cached figure under it.
        measured_at=(
            min(d.measured_at for d in destinations) if destinations else utcnow_naive()
        ),
        destinations=destinations,
    )


# ── POST /api/mounts/destinations/rename ─────────────────────────────────────


@router.post("/destinations/rename", response_model=RenameDestinationResult)
@log_call
async def rename_destination(
    body: RenameDestinationRequest,
    session: AsyncSession = Depends(get_session),
) -> RenameDestinationResult:
    """Rename a destination label in all BackupJob rows.

    The new destination directory must already be mounted.  No jobs using the
    old label may have an active run.  The old directory itself is not renamed
    on disk — only the DB references are updated.

    Returns the list of affected jobs.
    """
    # Validate that the new label is already mounted.
    new_path = os.path.join(DESTINATIONS_ROOT, body.new_label)
    if not await fs.run_probe(os.path.isdir, new_path, default=False):
        raise HTTPException(
            status_code=422,
            detail=f"New destination '{body.new_label}' is not mounted",
        )

    # Find all jobs that reference the old label.
    result = await session.execute(
        select(BackupJob).where(BackupJob.destination_label == body.old_label)
    )
    jobs = list(result.scalars().all())
    if not jobs:
        raise HTTPException(
            status_code=404,
            detail=f"No jobs found with destination_label='{body.old_label}'",
        )

    # Acquire per-job locks in deterministic order so a run cannot start
    # mid-rename, and reject if any affected job is active in memory or DB.
    affected_ids = sorted({uuid.UUID(j.id) for j in jobs})
    async with AsyncExitStack() as stack:
        for job_uuid in affected_ids:
            await stack.enter_async_context(run_dispatch.job_lock(job_uuid))

        for job_uuid in affected_ids:
            if await run_dispatch.is_job_running(session, job_uuid):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "A backup run is in progress for one or more affected jobs"
                    ),
                )

        # Reject exact or case-insensitive (new_label, name) collisions before
        # mutating any row so two jobs can never share /destinations/<new>/<name>.
        moving_names = {j.name.lower() for j in jobs}
        existing_on_new = (
            (
                await session.execute(
                    select(BackupJob).where(
                        BackupJob.destination_label == body.new_label,
                        func.lower(BackupJob.name).in_(moving_names),
                    )
                )
            )
            .scalars()
            .all()
        )
        if existing_on_new:
            colliding = ", ".join(sorted(j.name for j in existing_on_new))
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Destination '{body.new_label}' already has job(s) with "
                    f"colliding name(s): {colliding}"
                ),
            )

        # Update all matching jobs.
        for job in jobs:
            job.destination_label = body.new_label
        await session.commit()
    logger.info(
        "destination renamed old=%s new=%s affected_jobs=%d",
        body.old_label,
        body.new_label,
        len(jobs),
    )

    return RenameDestinationResult(
        affected_jobs=[AffectedJob(id=j.id, name=j.name) for j in jobs]
    )
