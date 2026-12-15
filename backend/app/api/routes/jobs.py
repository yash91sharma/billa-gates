"""FastAPI routes for BackupJob CRUD, triggers, lock recovery, and sub-resources."""

import asyncio
import hmac
import os
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.jobs import (
    JobCheckRequest,
    JobCommandResponse,
    JobCreate,
    JobResponse,
    JobToggleResponse,
    JobUpdate,
    LockInfo,
    RestoreInstructionsResponse,
    RunSummarySchema,
    SnapshotResponse,
    TriggerRunResponse,
    UnlockResponse,
    validate_schedule_value,
)
from app.core import config as config_module
from app.core import fs, paths
from app.core import scheduler as scheduler_module
from app.core.crypto import SecretKeyError, open_secret, seal_secret
from app.core.logging import get_logger, log_call
from app.core.time import to_utc_naive
from app.db.models import (
    RUN_SUMMARY_LOAD_OPTIONS,
    AppSettings,
    BackupJob,
    BackupRun,
    RunReason,
    RunStatus,
    TriggeredBy,
)
from app.services import (
    backup_runner,
    destination_usage,
    job_commands,
    repository,
    restic,
    run_dispatch,
    snapshot_listing,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])

_LOCK_DETAIL_LIMIT = 20
# Each `restic cat lock` derives the repository key (scrypt, tens of MiB), so
# describing twenty locks at once — twice per unlock — spikes memory on a small
# NAS. A few at a time keeps the latency close without the spike.
_LOCK_DETAIL_CONCURRENCY = 4
_UNSET = object()


# ── Private helpers ───────────────────────────────────────────────────────────


def _open_job_password(job: BackupJob) -> str:
    """Decrypt a job's stored restic password, turning key errors into 500."""
    try:
        return open_secret(job.restic_password, config_module.settings.bg_secret_key)
    except SecretKeyError as exc:
        logger.error("cannot decrypt restic_password job_id=%s: %s", job.id, exc)
        raise HTTPException(
            status_code=500,
            detail="Cannot read the stored restic password. Check BG_SECRET_KEY.",
        ) from None


@log_call
async def _get_job_or_404(job_id: str, session: AsyncSession) -> BackupJob:
    job = await session.get(BackupJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Not found")
    return job


@log_call
async def _ensure_no_active_run(
    job_id: str,
    session: AsyncSession,
    *,
    detail: str = "A run is in progress for this job; cancel it before editing.",
) -> None:
    if await run_dispatch.is_job_running(session, uuid.UUID(job_id)):
        raise HTTPException(status_code=409, detail=detail)


async def _raise_409_if_overlapping(run_id: str, session: AsyncSession) -> None:
    run = await session.get(BackupRun, run_id)
    if (
        run is not None
        and run.status == RunStatus.skipped
        and run.reason == RunReason.overlapping_run
    ):
        raise HTTPException(
            status_code=409,
            detail="A run is already in progress for this job",
        )


@log_call
async def _last_run(job_id: str, session: AsyncSession) -> RunSummarySchema | None:
    result = await session.execute(
        select(BackupRun)
        .options(*RUN_SUMMARY_LOAD_OPTIONS)
        .where(BackupRun.job_id == job_id)
        .order_by(BackupRun.started_at.desc())
        .limit(1)
    )
    run = result.scalar_one_or_none()
    return RunSummarySchema.model_validate(run) if run else None


@log_call
async def _latest_runs_by_job(
    job_ids: Sequence[str], session: AsyncSession
) -> dict[str, RunSummarySchema]:
    """Fetch the newest BackupRun summary for every ID in `job_ids` in one query."""
    if not job_ids:
        return {}
    ranked = (
        select(
            BackupRun.id.label("run_id"),
            func.row_number()
            .over(
                partition_by=BackupRun.job_id,
                order_by=BackupRun.started_at.desc(),
            )
            .label("rn"),
        )
        .where(BackupRun.job_id.in_(job_ids))
        .subquery()
    )
    result = await session.execute(
        select(BackupRun)
        .options(*RUN_SUMMARY_LOAD_OPTIONS)
        .join(ranked, BackupRun.id == ranked.c.run_id)
        .where(ranked.c.rn == 1)
    )
    return {
        run.job_id: RunSummarySchema.model_validate(run)
        for run in result.scalars().all()
    }


@log_call
def _next_run_time(job_id: str) -> datetime | None:
    sched: Any = scheduler_module.scheduler
    sched_job: Any = sched.get_job(job_id)
    return None if sched_job is None else sched_job.next_run_time


@log_call
async def _build_job_response(
    job: BackupJob,
    session: AsyncSession,
    *,
    last_run: RunSummarySchema | None | object = _UNSET,
) -> dict[str, object]:
    resolved_last_run = (
        await _last_run(job.id, session) if last_run is _UNSET else last_run
    )
    return {
        **{c.key: getattr(job, c.key) for c in job.__table__.columns},
        "restic_password": None,
        "repository_path": repository.build_repo_path(job.destination_label, job.name),
        "next_run_time": _next_run_time(job.id),
        "last_run": resolved_last_run,
    }


@log_call
async def _validate_source_mount(source_label: str) -> None:
    """Raise 422 if `/sources/<label>` is not mounted or lacks its sentinel file."""
    dir_ok, sentinel_ok = await asyncio.gather(
        fs.run_probe(
            os.path.isdir, f"{paths.SOURCES_ROOT}/{source_label}", default=False
        ),
        fs.run_probe(
            backup_runner.check_mount_file_exists, source_label, default=False
        ),
    )
    if not dir_ok:
        raise HTTPException(
            status_code=422,
            detail=f"Source mount '/sources/{source_label}' is not mounted",
        )
    if not sentinel_ok:
        source_path = backup_runner.build_source_path(source_label)
        raise HTTPException(
            status_code=422,
            detail=(
                f"Backup source '{source_path}' has no '.billa_gates_check' "
                f"sentinel file at its root — the drive is probably not "
                "attached, or that folder is not the one you meant."
            ),
        )


@log_call
async def _validate_mounts(source_label: str, destination_label: str) -> None:
    """Validate source & destination mounts + sentinels concurrently (422 on fail)."""
    src_dir, src_sentinel, dst_dir, dst_sentinel = await asyncio.gather(
        fs.run_probe(
            os.path.isdir, f"{paths.SOURCES_ROOT}/{source_label}", default=False
        ),
        fs.run_probe(
            backup_runner.check_mount_file_exists, source_label, default=False
        ),
        fs.run_probe(
            os.path.isdir,
            f"{paths.DESTINATIONS_ROOT}/{destination_label}",
            default=False,
        ),
        fs.run_probe(
            backup_runner.check_destination_mount_file_exists,
            destination_label,
            default=False,
        ),
    )
    if not src_dir:
        raise HTTPException(
            status_code=422,
            detail=f"Source mount '/sources/{source_label}' is not mounted",
        )
    if not src_sentinel:
        source_path = backup_runner.build_source_path(source_label)
        raise HTTPException(
            status_code=422,
            detail=(
                f"Backup source '{source_path}' has no '.billa_gates_check' "
                f"sentinel file at its root — the drive is probably not "
                f"attached, or that folder is not the one you meant. Refusing "
                f"to create the job."
            ),
        )
    if not dst_dir:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Destination mount '/destinations/{destination_label}' is not mounted"
            ),
        )
    if not dst_sentinel:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Destination mount '/destinations/{destination_label}' is "
                f"present but its '.billa_gates_check' sentinel file was not "
                f"found — the drive is probably not attached. Refusing to "
                f"initialize a repository there."
            ),
        )


@log_call
async def _check_duplicate(
    source_label: str,
    destination_label: str,
    session: AsyncSession,
    exclude_id: str | None = None,
) -> None:
    """Raise 409 if another job already uses `(source_label, destination_label)`."""
    stmt = select(BackupJob).where(
        BackupJob.source_label == source_label,
        BackupJob.destination_label == destination_label,
    )
    if exclude_id:
        stmt = stmt.where(BackupJob.id != exclude_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "A job with the same source label and destination label "
                    "already exists"
                ),
                "conflicting_job_id": existing.id,
                "conflicting_job_name": existing.name,
            },
        )


@log_call
async def _check_duplicate_name(
    name: str,
    destination_label: str,
    session: AsyncSession,
) -> None:
    """Raise 409 if a job owns `/destinations/<dest>/<name>` (case-insensitive)."""
    existing = (
        (
            await session.execute(
                select(BackupJob).where(
                    func.lower(BackupJob.name) == name.lower(),
                    BackupJob.destination_label == destination_label,
                )
            )
        )
        .scalars()
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    f"A job named '{existing.name}' already uses the repository "
                    f"at {repository.build_repo_path(destination_label, existing.name)}"
                ),
                "conflicting_job_id": existing.id,
                "conflicting_job_name": existing.name,
            },
        )


@log_call
async def _provision_repository(
    name: str, destination_label: str, password: str
) -> None:
    """Initialize or adopt the job's repository, or raise 422."""
    repo_path = repository.build_repo_path(destination_label, name)
    outcome, detail = await repository.ensure_repository(repo_path, password)

    if outcome in (repository.RepoOutcome.adopted, repository.RepoOutcome.initialized):
        logger.info(
            "job create %s repo repo=%s name=%s", outcome.value, repo_path, name
        )
        return

    messages = {
        repository.RepoOutcome.wrong_password: (
            f"A repository already exists at '{repo_path}' but the password "
            f"does not match it. Use the password that repository was created "
            f"with, or choose a different job name."
        ),
        repository.RepoOutcome.init_failed: (
            f"Failed to initialize a repository at '{repo_path}'."
        ),
        repository.RepoOutcome.unreachable: (
            f"Could not reach the repository at '{repo_path}'. The destination "
            f"may be disconnected or unresponsive."
        ),
    }
    message = messages[outcome]
    if detail:
        message = f"{message}\n\nrestic: {detail}"
    raise HTTPException(status_code=422, detail=message)


def _validate_update_payload(job: BackupJob, update_data: dict[str, Any]) -> None:
    """Validate nullability, immutable repo identity fields, and merged schedule."""
    # Absent and explicit null both mean "keep the stored password".
    if update_data.get("restic_password") is None:
        update_data.pop("restic_password", None)

    for field, value in update_data.items():
        column = BackupJob.__table__.columns.get(field)
        if value is None and column is not None and not column.nullable:
            raise HTTPException(status_code=422, detail=f"{field} cannot be null")

    if (
        "destination_label" in update_data
        and update_data["destination_label"] != job.destination_label
    ):
        raise HTTPException(
            status_code=422,
            detail="destination_label cannot be changed after job creation",
        )

    if "name" in update_data and update_data["name"] != job.name:
        raise HTTPException(
            status_code=422,
            detail=(
                "name cannot be changed after job creation — it names the "
                "repository directory on disk. Create a new job to use a "
                "different name."
            ),
        )

    if "restic_password" in update_data:
        stored_password = _open_job_password(job)
        if not hmac.compare_digest(update_data["restic_password"], stored_password):
            raise HTTPException(
                status_code=422,
                detail=(
                    "restic_password cannot be changed after job creation — the "
                    "repository is encrypted with it"
                ),
            )
        # Re-sending identical password is a no-op; never overwrite sealed ciphertext.
        update_data.pop("restic_password", None)

    if "schedule_type" in update_data or "schedule_value" in update_data:
        effective_type = update_data.get("schedule_type", job.schedule_type)
        effective_value = update_data.get("schedule_value", job.schedule_value)
        try:
            validate_schedule_value(effective_type, effective_value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))


async def _dispatch_manual_trigger(
    job_id: str,
    session: AsyncSession,
    trigger: Callable[[uuid.UUID], Awaitable[str | None]],
) -> TriggerRunResponse:
    await _get_job_or_404(job_id, session)
    run_id = await trigger(uuid.UUID(job_id))
    if run_id is None:
        raise HTTPException(status_code=404, detail="Not found")
    await _raise_409_if_overlapping(run_id, session)
    return TriggerRunResponse(run_id=run_id)


@log_call
async def _describe_locks(
    repo_path: str, password: str, timeout: int
) -> list[dict[str, Any]]:
    """List and describe repository locks, a few at a time (503 if unreachable)."""
    rc, stdout, stderr = await restic.restic_list_locks(repo_path, password, timeout)
    if rc != 0:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Could not read the lock list for the repository at "
                f"'{repo_path}'. The destination is probably not mounted.\n\n"
                f"restic: {(stderr or stdout).strip()}"
            ),
        )

    lock_ids = restic.parse_lock_ids(stdout)
    described_ids = lock_ids[:_LOCK_DETAIL_LIMIT]
    slots = asyncio.Semaphore(_LOCK_DETAIL_CONCURRENCY)

    async def _cat(lock_id: str) -> tuple[int, str, str]:
        async with slots:
            return await restic.restic_cat_lock(repo_path, password, lock_id, timeout)

    cat_results = await asyncio.gather(*(_cat(lock_id) for lock_id in described_ids))

    now = datetime.now(timezone.utc)
    locks: list[dict[str, Any]] = []
    for index, lock_id in enumerate(lock_ids):
        detail_stdout = ""
        if index < len(cat_results):
            cat_rc, cat_stdout, _ = cat_results[index]
            if cat_rc == 0:
                detail_stdout = cat_stdout
        info: dict[str, Any] = dict(restic.parse_lock_details(lock_id, detail_stdout))
        created_at = info.get("created_at")
        info["age_seconds"] = (
            int((now - created_at).total_seconds()) if created_at else None
        )
        locks.append(info)
    return locks


# ── CRUD routes ───────────────────────────────────────────────────────────────


@router.get("", response_model=list[JobResponse])
@log_call
async def list_jobs(
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, object]]:
    """Return all backup jobs with `next_run_time` and `last_run`."""
    jobs = list((await session.execute(select(BackupJob))).scalars().all())
    latest_runs = await _latest_runs_by_job([j.id for j in jobs], session)
    return [
        await _build_job_response(job, session, last_run=latest_runs.get(job.id))
        for job in jobs
    ]


@router.post("", response_model=JobResponse, status_code=201)
@log_call
async def create_job(
    body: JobCreate, session: AsyncSession = Depends(get_session)
) -> dict[str, object]:
    """Create a new BackupJob and provision or adopt its restic repository."""
    await _validate_mounts(body.source_label, body.destination_label)
    await _check_duplicate(body.source_label, body.destination_label, session)
    await _check_duplicate_name(body.name, body.destination_label, session)
    await _provision_repository(body.name, body.destination_label, body.restic_password)

    job_data = body.model_dump()
    job_data["restic_password"] = seal_secret(
        body.restic_password, config_module.settings.bg_secret_key
    )
    job = BackupJob(**job_data)
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail="A job with that name on this destination already exists",
        ) from None
    await session.refresh(job)
    logger.info(
        "job created job_id=%s name=%s source=%s dest=%s schedule=%s/%s enabled=%s",
        job.id,
        job.name,
        job.source_label,
        job.destination_label,
        job.schedule_type,
        job.schedule_value,
        job.enabled,
    )

    if job.enabled:
        scheduler_module.register_job(job, require_running=True)

    return await _build_job_response(job, session)


@router.get("/{job_id}", response_model=JobResponse)
@log_call
async def get_job(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, object]:
    """Return a single BackupJob by ID."""
    job = await _get_job_or_404(job_id, session)
    return await _build_job_response(job, session)


@router.put("/{job_id}", response_model=JobResponse)
@log_call
async def update_job(
    job_id: str,
    body: JobUpdate,
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    """Partial update of a BackupJob (immutable repo fields rejected with 422)."""
    async with run_dispatch.job_lock(uuid.UUID(job_id)):
        job = await _get_job_or_404(job_id, session)
        await _ensure_no_active_run(job_id, session)

        update_data = body.model_dump(exclude_unset=True)
        _validate_update_payload(job, update_data)

        await _check_duplicate(
            update_data.get("source_label", job.source_label),
            update_data.get("destination_label", job.destination_label),
            session,
            exclude_id=job_id,
        )

        if (
            "source_label" in update_data
            and update_data["source_label"] != job.source_label
        ):
            await _validate_source_mount(update_data["source_label"])

        # updated_at is left to the column's onupdate: it moves only when a
        # field really changed. The edit form round-trips every field, so a
        # hand-set stamp here made every unchanged save look like an edit.
        for field, value in update_data.items():
            setattr(job, field, value)

        await session.commit()
        await session.refresh(job)
        logger.info("job updated job_id=%s fields=%s", job.id, sorted(update_data))

        if job.enabled:
            scheduler_module.register_job(job, require_running=True)
        else:
            scheduler_module.remove_job(job_id)

    return await _build_job_response(job, session)


@router.delete("/{job_id}", status_code=204)
@log_call
async def delete_job(
    job_id: str,
    delete_repository: bool = False,
    session: AsyncSession = Depends(get_session),
) -> None:
    """Delete a BackupJob (and optionally its on-disk restic repository)."""
    job_uuid = uuid.UUID(job_id)
    async with run_dispatch.job_lock(job_uuid):
        job = await _get_job_or_404(job_id, session)
        await _ensure_no_active_run(
            job_id, session, detail="A backup run is in progress for this job"
        )

        if delete_repository:
            repo_path = repository.build_repo_path(job.destination_label, job.name)
            try:
                removed = await repository.remove_repository(repo_path)
            except repository.RepositoryError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            logger.info(
                "job delete removed repo repo=%s job_id=%s existed=%s",
                repo_path,
                job_id,
                removed,
            )
            # Both caches would otherwise keep describing a repository that is
            # gone: the drive's usage for up to 300s, and its snapshots to a job
            # recreated under the same name. Same non-raising calls the
            # pipelines make in their ``finally``.
            snapshot_listing.invalidate(repo_path)
            destination_usage.invalidate(job.destination_label)

        scheduler_module.remove_job(job_id)
        job_name = job.name
        await session.delete(job)
        await session.commit()

    backup_runner.job_locks.pop(job_uuid, None)
    logger.info(
        "job deleted job_id=%s name=%s repo_deleted=%s",
        job_id,
        job_name,
        delete_repository,
    )


# ── Action routes ─────────────────────────────────────────────────────────────


@router.post("/{job_id}/run", response_model=TriggerRunResponse)
@log_call
async def trigger_run(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> TriggerRunResponse:
    """Manually trigger a backup run."""
    return await _dispatch_manual_trigger(
        job_id, session, lambda jid: backup_runner.trigger_run(jid, TriggeredBy.manual)
    )


@router.post("/{job_id}/prune", response_model=TriggerRunResponse)
@log_call
async def trigger_prune(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> TriggerRunResponse:
    """Manually trigger a standalone `restic prune` run."""
    return await _dispatch_manual_trigger(
        job_id,
        session,
        lambda jid: backup_runner.trigger_prune(jid, TriggeredBy.manual),
    )


@router.post("/{job_id}/check", response_model=TriggerRunResponse)
@log_call
async def trigger_check(
    job_id: str,
    body: JobCheckRequest,
    session: AsyncSession = Depends(get_session),
) -> TriggerRunResponse:
    """Manually trigger a standalone `restic check` verification run."""
    return await _dispatch_manual_trigger(
        job_id,
        session,
        lambda jid: backup_runner.trigger_check(
            jid,
            TriggeredBy.manual,
            check_mode=body.check_mode.value,
            subset_percent=body.check_subset_percent,
            timeout_hours=body.timeout_hours,
        ),
    )


@router.post("/{job_id}/enable", response_model=JobToggleResponse)
@log_call
async def enable_job(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> JobToggleResponse:
    """Enable the job and register it with the scheduler."""
    job = await _get_job_or_404(job_id, session)
    job.enabled = True
    await session.commit()
    scheduler_module.register_job(job, require_running=True)
    logger.info("job enabled job_id=%s", job_id)
    return JobToggleResponse(id=job.id, enabled=True)


@router.post("/{job_id}/disable", response_model=JobToggleResponse)
@log_call
async def disable_job(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> JobToggleResponse:
    """Disable the job and remove it from the scheduler."""
    job = await _get_job_or_404(job_id, session)
    job.enabled = False
    await session.commit()
    scheduler_module.remove_job(job_id)
    logger.info("job disabled job_id=%s", job_id)
    return JobToggleResponse(id=job.id, enabled=False)


@router.post("/{job_id}/unlock", response_model=UnlockResponse)
@log_call
async def unlock_job(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> UnlockResponse:
    """Force-remove all locks (`--remove-all`) and report removed vs remaining."""
    async with run_dispatch.job_lock(uuid.UUID(job_id)):
        job = await _get_job_or_404(job_id, session)
        await _ensure_no_active_run(
            job_id, session, detail="A backup run is in progress for this job"
        )

        settings = await session.get(AppSettings, 1)
        timeout = settings.metadata_timeout_seconds if settings else 600
        repo_path = repository.build_repo_path(job.destination_label, job.name)
        job_password = _open_job_password(job)

        before = await _describe_locks(repo_path, job_password, timeout)

        rc, stdout, stderr = await restic.restic_unlock(
            repo_path=repo_path,
            password=job_password,
            timeout_seconds=timeout,
            remove_all=True,
        )
        if rc != 0:
            raise HTTPException(
                status_code=503,
                detail=(
                    f"restic could not remove the locks on the repository at "
                    f"'{repo_path}'.\n\nrestic: {(stderr or stdout).strip()}"
                ),
            )

        remaining = await _describe_locks(repo_path, job_password, timeout)
        remaining_ids = {lock["id"] for lock in remaining}
        removed = [lock for lock in before if lock["id"] not in remaining_ids]

    logger.info(
        "unlock job_id=%s removed=%d remaining=%d", job_id, len(removed), len(remaining)
    )
    return UnlockResponse(
        removed=[LockInfo(**lock) for lock in removed],
        remaining=[LockInfo(**lock) for lock in remaining],
        output=(stdout or stderr).strip(),
    )


# ── Sub-resource routes ───────────────────────────────────────────────────────


@router.get("/{job_id}/runs", response_model=list[RunSummarySchema])
@log_call
async def list_job_runs(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> Sequence[BackupRun]:
    """Return run summaries for a job ordered newest first (output blobs deferred)."""
    await _get_job_or_404(job_id, session)
    result = await session.execute(
        select(BackupRun)
        .options(*RUN_SUMMARY_LOAD_OPTIONS)
        .where(BackupRun.job_id == job_id)
        .order_by(BackupRun.started_at.desc())
    )
    return result.scalars().all()


@router.get("/{job_id}/commands", response_model=list[JobCommandResponse])
@log_call
async def list_job_commands(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> list[dict[str, object]]:
    """Return the exact restic commands this job's runs and buttons issue."""
    job = await _get_job_or_404(job_id, session)
    settings = await session.get(AppSettings, 1)
    auto_unlock = settings.auto_unlock if settings else True
    return job_commands.build_job_commands(job, auto_unlock=auto_unlock)


@router.get("/{job_id}/restore", response_model=RestoreInstructionsResponse)
@log_call
async def get_restore_instructions(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, object]:
    """Return shell-quoted manual restore commands for this job."""
    job = await _get_job_or_404(job_id, session)
    mounted = await job_commands.restore_root_mounted()
    return job_commands.build_restore_instructions(job, restore_root_mounted=mounted)


@router.get("/{job_id}/snapshots", response_model=list[SnapshotResponse])
@log_call
async def list_job_snapshots(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> list[SnapshotResponse]:
    """Query restic live for this job's snapshots, newest first."""
    job = await _get_job_or_404(job_id, session)
    settings = await session.get(AppSettings, 1)
    timeout = settings.metadata_timeout_seconds if settings else 600
    repo_path = repository.build_repo_path(job.destination_label, job.name)
    job_password = _open_job_password(job)
    try:
        raw = await snapshot_listing.list_snapshots(
            repo_path, job_password, timeout_seconds=timeout
        )
    except snapshot_listing.SnapshotListingError as exc:
        logger.error(
            "snapshot listing failed job_id=%s repo=%s error=%s", job_id, repo_path, exc
        )
        raise HTTPException(
            status_code=503,
            detail=(
                f"Could not list snapshots for the repository at '{repo_path}'. "
                f"The destination is probably not mounted — the snapshots "
                f"themselves are unaffected.\n\n{exc}"
            ),
        )
    validated = [SnapshotResponse.model_validate(s) for s in raw]
    return sorted(validated, key=lambda s: to_utc_naive(s.snapshot_time), reverse=True)
