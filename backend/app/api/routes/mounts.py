"""FastAPI routes for mount discovery, capacity usage, and destination rename."""

import asyncio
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

SOURCES_ROOT = "/sources"
DESTINATIONS_ROOT = "/destinations"


@log_call
def _list_dirs(root: str) -> list[str]:
    """Return immediate subdirectory names under `root`, or `[]` if missing."""
    try:
        with os.scandir(root) as it:
            return [entry.name for entry in it if entry.is_dir()]
    except FileNotFoundError:
        return []


@router.get("/sources", response_model=list[str])
@log_call
async def list_sources() -> list[str]:
    """Return directory names under SOURCES_ROOT (empty list on probe timeout)."""
    return await fs.run_probe(_list_dirs, SOURCES_ROOT, default=[])


@router.get("/destinations", response_model=list[str])
@log_call
async def list_destinations() -> list[str]:
    """Return directory names under DESTINATIONS_ROOT (empty list on timeout)."""
    return await fs.run_probe(_list_dirs, DESTINATIONS_ROOT, default=[])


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
    """Report capacity for every mounted or job-referenced destination (always 200)."""
    dir_names, job_rows = await asyncio.gather(
        fs.run_probe(_list_dirs, DESTINATIONS_ROOT, default=[]),
        session.execute(select(BackupJob.destination_label, BackupJob.name)),
    )
    labels = set(dir_names)
    job_names: dict[str, list[str]] = {}
    for dest_label, job_name in job_rows.all():
        job_names.setdefault(dest_label, []).append(job_name)
    labels |= set(job_names)

    measurements = await destination_usage.list_usage(
        labels,
        sentinel_check=backup_runner.check_destination_mount_file_exists,
        use_cache=not refresh,
    )

    destinations = [
        DestinationUsage.model_validate(m).model_copy(
            update={
                "shares_filesystem_with": list(m.shares_filesystem_with),
                "job_count": len(names := job_names.get(m.label, [])),
                "job_names": sorted(names),
            }
        )
        for m in measurements
    ]

    return DestinationUsageResponse(
        measured_at=(
            min(d.measured_at for d in destinations) if destinations else utcnow_naive()
        ),
        destinations=destinations,
    )


@router.post("/destinations/rename", response_model=RenameDestinationResult)
@log_call
async def rename_destination(
    body: RenameDestinationRequest,
    session: AsyncSession = Depends(get_session),
) -> RenameDestinationResult:
    """Update `destination_label` on all matching BackupJob rows (touches no files)."""
    new_path = os.path.join(DESTINATIONS_ROOT, body.new_label)
    if not await fs.run_probe(os.path.isdir, new_path, default=False):
        raise HTTPException(
            status_code=422,
            detail=f"New destination '{body.new_label}' is not mounted",
        )

    jobs = list(
        (
            await session.execute(
                select(BackupJob).where(BackupJob.destination_label == body.old_label)
            )
        )
        .scalars()
        .all()
    )
    if not jobs:
        raise HTTPException(
            status_code=404,
            detail=f"No jobs found with destination_label='{body.old_label}'",
        )

    affected_ids = sorted({uuid.UUID(j.id) for j in jobs})
    async with AsyncExitStack() as stack:
        for job_uuid in affected_ids:
            await stack.enter_async_context(run_dispatch.job_lock(job_uuid))

        for job_uuid in affected_ids:
            if await run_dispatch.is_job_running(session, job_uuid):
                raise HTTPException(
                    status_code=409,
                    detail="A backup run is in progress for one or more affected jobs",
                )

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
