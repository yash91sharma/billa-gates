"""FastAPI routes for AppSettings, restic update checks, and health."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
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

# GitHub releases API endpoint for restic.
_GITHUB_RESTIC_URL = "https://api.github.com/repos/restic/restic/releases/latest"


@log_call
async def _get_or_create_settings(session: AsyncSession) -> AppSettings:
    """Return AppSettings(id=1), creating it with defaults if it does not exist."""
    settings = await session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(
            id=1,
            default_job_timeout_hours=24,
        )
        session.add(settings)
        await session.commit()
    return settings


@log_call
def _settings_response(settings: AppSettings) -> dict[str, object]:
    """Build a SettingsResponse dict."""
    return {
        "id": settings.id,
        "notify_on_start": settings.notify_on_start,
        "notify_on_success": settings.notify_on_success,
        "notify_on_failure": settings.notify_on_failure,
        "notify_on_warning": settings.notify_on_warning,
        "notify_on_verification": settings.notify_on_verification,
        "default_job_timeout_hours": settings.default_job_timeout_hours,
        "keep_last_runs": settings.keep_last_runs,
        "auto_unlock": settings.auto_unlock,
        "metadata_timeout_seconds": settings.metadata_timeout_seconds,
        "restic_version": settings.restic_version,
    }


@router.get("/settings", response_model=SettingsResponse)
@log_call
async def get_settings(
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    """Return the current AppSettings, creating the singleton row if needed."""
    settings = await _get_or_create_settings(session)
    return _settings_response(settings)


@router.put("/settings", response_model=SettingsResponse)
@log_call
async def update_settings(
    body: SettingsUpdate,
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    """Upsert AppSettings."""
    settings = await _get_or_create_settings(session)

    settings.notify_on_start = body.notify_on_start
    settings.notify_on_success = body.notify_on_success
    settings.notify_on_failure = body.notify_on_failure
    settings.notify_on_warning = body.notify_on_warning
    settings.notify_on_verification = body.notify_on_verification
    settings.default_job_timeout_hours = body.default_job_timeout_hours
    settings.keep_last_runs = body.keep_last_runs
    settings.auto_unlock = body.auto_unlock
    settings.metadata_timeout_seconds = body.metadata_timeout_seconds

    await session.commit()
    logger.info(
        "app settings updated timeout_hours=%s keep_last_runs=%s",
        settings.default_job_timeout_hours,
        settings.keep_last_runs,
    )
    return _settings_response(settings)


@router.get("/settings/restic-update-check", response_model=ResticUpdateCheck)
@log_call
async def restic_update_check(
    session: AsyncSession = Depends(get_session),
) -> ResticUpdateCheck:
    """Compare the installed restic version against the latest GitHub release."""
    import httpx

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

    update_available = None if latest is None else (latest != current)

    return ResticUpdateCheck(
        current=current,
        latest=latest,
        update_available=update_available,
    )


@health_router.get("/health", response_model=HealthResponse)
@log_call
async def health(session: AsyncSession = Depends(get_session)) -> HealthResponse:
    """Return scheduler state, restic version, and DB liveness."""
    scheduler_running = scheduler_module.scheduler.running

    try:
        await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        logger.error("health db check failed: %s", exc)
        db_ok = False

    settings = await session.get(AppSettings, 1)
    restic_version = settings.restic_version if settings else None

    return HealthResponse(
        scheduler_running=scheduler_running,
        restic_version=restic_version,
        db_ok=db_ok,
    )
