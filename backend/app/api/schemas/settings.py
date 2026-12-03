"""Pydantic schemas for AppSettings and health/utility endpoints."""

from typing import Optional

from pydantic import BaseModel, Field


class SettingsUpdate(BaseModel):
    """Fields accepted when updating AppSettings via PUT /api/settings."""

    notify_on_start: bool = True
    notify_on_success: bool = True
    notify_on_failure: bool = True
    notify_on_warning: bool = True
    notify_on_verification: bool = True
    default_job_timeout_hours: int = Field(24, ge=1, le=168)
    keep_last_runs: int = Field(100, ge=1, le=10000)
    auto_unlock: bool = True
    metadata_timeout_seconds: int = Field(600, ge=10, le=86400)


class SettingsResponse(BaseModel):
    """Full settings record returned by GET/PUT /api/settings."""

    id: int
    notify_on_start: bool
    notify_on_success: bool
    notify_on_failure: bool
    notify_on_warning: bool
    notify_on_verification: bool
    default_job_timeout_hours: int
    keep_last_runs: int
    auto_unlock: bool
    metadata_timeout_seconds: int
    restic_version: Optional[str] = None


class HealthResponse(BaseModel):
    """Response shape for GET /api/health."""

    scheduler_running: bool
    restic_version: Optional[str]
    db_ok: bool


class ResticUpdateCheck(BaseModel):
    """Response shape for GET /api/settings/restic-update-check."""

    current: Optional[str]
    latest: Optional[str]
    update_available: Optional[bool]
