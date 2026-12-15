"""FastAPI routes for AppSettings, restic update checks, and health."""

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.settings import (
    HealthResponse,
    ResticUpdateCheck,
    SettingsResponse,
    SettingsUpdate,
)
from app.core import scheduler as scheduler_module
from app.core.logging import get_logger, log_call
from app.core.net import safe_async_transport
from app.db.models import AppSettings

logger = get_logger(__name__)

router = APIRouter(tags=["settings"])
health_router = APIRouter(tags=["health"])

_GITHUB_RESTIC_URL = "https://api.github.com/repos/restic/restic/releases/latest"


@log_call
async def _get_or_create_settings(session: AsyncSession) -> AppSettings:
    """Return AppSettings(id=1), creating it with defaults if absent."""
    settings = await session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1, default_job_timeout_hours=24)
        session.add(settings)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            settings = await session.get(AppSettings, 1)
            if settings is None:
                raise
    return settings


@router.get("/settings", response_model=SettingsResponse)
@log_call
async def get_settings(
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    """Return AppSettings, creating the singleton row if needed."""
    return SettingsResponse.model_validate(await _get_or_create_settings(session))


@router.put("/settings", response_model=SettingsResponse)
@log_call
async def update_settings(
    body: SettingsUpdate,
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    """Upsert AppSettings."""
    settings = await _get_or_create_settings(session)
    for field, value in body.model_dump().items():
        setattr(settings, field, value)
    await session.commit()
    logger.info(
        "app settings updated timeout_hours=%s keep_last_runs=%s",
        settings.default_job_timeout_hours,
        settings.keep_last_runs,
    )
    return SettingsResponse.model_validate(settings)


@router.get("/settings/restic-update-check", response_model=ResticUpdateCheck)
@log_call
async def restic_update_check(
    session: AsyncSession = Depends(get_session),
) -> ResticUpdateCheck:
    """Compare installed restic version against latest GitHub release."""
    settings = await session.get(AppSettings, 1)
    current = settings.restic_version if settings else None
    if current is None:
        return ResticUpdateCheck(current=None, latest=None, update_available=None)

    try:
        async with httpx.AsyncClient(
            transport=safe_async_transport(), timeout=10.0
        ) as client:
            resp = await client.get(_GITHUB_RESTIC_URL)
        tag = resp.json().get("tag_name", "")
        latest = tag.lstrip("v") or None
    except Exception as exc:
        logger.warning("restic update check failed: %s", exc)
        return ResticUpdateCheck(current=current, latest=None, update_available=None)

    return ResticUpdateCheck(
        current=current,
        latest=latest,
        update_available=None if latest is None else _is_newer(latest, current),
    )


def _parse_version(version: str) -> tuple[int, ...] | None:
    """`0.20.0` → (0, 20, 0); None for anything that is not dotted integers."""
    parts = version.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _is_newer(latest: str, current: str) -> bool:
    """Whether `latest` is a newer release than `current`.

    Compared as numbers: a plain `!=` offered an "update" to a build newer than
    the latest release. A version that does not parse falls back to `!=`.
    """
    latest_v, current_v = _parse_version(latest), _parse_version(current)
    if latest_v is None or current_v is None:
        return latest != current
    return latest_v > current_v


@health_router.get("/health", response_model=HealthResponse)
@log_call
async def health(session: AsyncSession = Depends(get_session)) -> HealthResponse:
    """Return scheduler state, restic version, and DB liveness."""
    scheduler_running = scheduler_module.scheduler.running
    restic_version: str | None = None
    try:
        await session.execute(text("SELECT 1"))
        db_ok = True
        settings = await session.get(AppSettings, 1)
        restic_version = settings.restic_version if settings else None
    except Exception as exc:
        logger.error("health db check failed: %s", exc)
        db_ok = False

    return HealthResponse(
        scheduler_running=scheduler_running,
        restic_version=restic_version,
        db_ok=db_ok,
    )
