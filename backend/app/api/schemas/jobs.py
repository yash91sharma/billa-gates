"""Pydantic schemas for BackupJob requests and responses."""

import re
from datetime import datetime
from typing import Annotated, Any

from apscheduler.triggers.cron import CronTrigger
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core.core_schema import ValidationInfo

from app.api.schemas.base import UTCDateTime, validate_label
from app.core.time import utcnow_aware
from app.db.models import CheckMode, CompressionMode, ScheduleType

_INTERVAL_RE = re.compile(r"^([1-9][0-9]*)(h|d|m)$")
_MIN_CRON_INTERVAL_SECONDS = 3600
_MIN_INTERVAL_MINUTES = 5

# Restic-imposed limits (verified against restic 0.20.0).
_PACK_SIZE_MIN_MIB = 4
_PACK_SIZE_MAX_MIB = 128
_KEEP_WITHIN_RE = re.compile(r"^(?:\d+[ymdh])+$")
_MIN_TIMEOUT_HOURS = 1
_MAX_TIMEOUT_HOURS = 168

RetainCount = Annotated[int | None, Field(default=None, ge=1, le=9999)]
PackSizeMiB = Annotated[
    int | None, Field(default=None, ge=_PACK_SIZE_MIN_MIB, le=_PACK_SIZE_MAX_MIB)
]
TimeoutHours = Annotated[
    int | None, Field(default=None, ge=_MIN_TIMEOUT_HOURS, le=_MAX_TIMEOUT_HOURS)
]
SubsetPercent = Annotated[int | None, Field(default=None, ge=1, le=100)]


def _validate_keep_within(value: str, field_name: str) -> str:
    if not _KEEP_WITHIN_RE.fullmatch(value):
        raise ValueError(
            f"{field_name} must be a restic duration: one or more "
            f"<number><unit> pairs using y, m, d, or h — for example '30d', "
            f"'48h', or '2y5m7d3h'. Weeks ('8w'), spaces, decimals, and bare "
            f"numbers are rejected by restic"
        )
    return value


def validate_schedule_value(schedule_type: ScheduleType, schedule_value: str) -> None:
    """Validate schedule_value against schedule_type rules (5m interval, 1h cron)."""
    if schedule_type == ScheduleType.interval:
        m = _INTERVAL_RE.match(schedule_value)
        if not m:
            raise ValueError(
                "Interval must be in the format '6h', '1d', or '30m' "
                "(positive integer followed by h/d/m)"
            )
        n, unit = int(m.group(1)), m.group(2)
        if unit == "m" and n < _MIN_INTERVAL_MINUTES:
            raise ValueError(f"Minimum interval is {_MIN_INTERVAL_MINUTES} minutes")

    elif schedule_type == ScheduleType.cron:
        cron: Any = CronTrigger
        try:
            trigger: Any = cron.from_crontab(schedule_value)
        except Exception:
            raise ValueError(f"Invalid cron expression: {schedule_value!r}")

        now = utcnow_aware()
        t1: datetime | None = trigger.get_next_fire_time(None, now)
        if t1 is not None:
            t2: datetime | None = trigger.get_next_fire_time(t1, t1)
            if (
                t2 is not None
                and (t2 - t1).total_seconds() < _MIN_CRON_INTERVAL_SECONDS
            ):
                raise ValueError(
                    "Cron schedule fires more than once per hour; "
                    "minimum allowed frequency is hourly"
                )


class _JobOptionFields(BaseModel):
    """Shared optional retention, backup, and check fields for JobCreate & JobUpdate."""

    retain_keep_last: RetainCount = None
    retain_keep_hourly: RetainCount = None
    retain_keep_daily: RetainCount = None
    retain_keep_weekly: RetainCount = None
    retain_keep_monthly: RetainCount = None
    retain_keep_yearly: RetainCount = None
    retain_keep_within: str | None = None
    retain_keep_within_hourly: str | None = None
    retain_keep_within_daily: str | None = None
    retain_keep_within_weekly: str | None = None
    retain_keep_within_monthly: str | None = None
    retain_keep_within_yearly: str | None = None

    exclude_patterns: list[str] | None = None
    exclude_if_present: list[str] | None = None
    tags: list[str] | None = None
    compression: CompressionMode | None = None
    pack_size: PackSizeMiB = None
    read_concurrency: int | None = Field(None, ge=1)
    timeout_hours: TimeoutHours = None

    check_mode: CheckMode | None = None
    check_subset_percent: SubsetPercent = None
    check_timeout_hours: TimeoutHours = None

    @field_validator(
        "retain_keep_within",
        "retain_keep_within_hourly",
        "retain_keep_within_daily",
        "retain_keep_within_weekly",
        "retain_keep_within_monthly",
        "retain_keep_within_yearly",
    )
    @classmethod
    def validate_keep_within(cls, v: str | None, info: ValidationInfo) -> str | None:
        return v if v is None else _validate_keep_within(v, info.field_name or "value")


class JobCreate(_JobOptionFields):
    """Fields required (or optional) when creating a BackupJob."""

    name: str = Field(max_length=128)
    source_label: str
    destination_label: str
    restic_password: str
    schedule_type: ScheduleType
    schedule_value: str
    enabled: bool = True

    exclude_caches: bool = False
    one_file_system: bool = False
    no_scan: bool = False
    check_enabled: bool = False

    @field_validator("name", "source_label", "destination_label")
    @classmethod
    def validate_path_labels(cls, v: str, info: ValidationInfo) -> str:
        return validate_label(v, info.field_name or "value")

    @model_validator(mode="after")
    def validate_schedule(self) -> "JobCreate":
        validate_schedule_value(self.schedule_type, self.schedule_value)
        return self


class JobUpdate(_JobOptionFields):
    """Partial update for a BackupJob — every field is optional."""

    name: str | None = Field(None, max_length=128)
    source_label: str | None = None
    destination_label: str | None = None
    restic_password: str | None = None
    schedule_type: ScheduleType | None = None
    schedule_value: str | None = None
    enabled: bool | None = None

    exclude_caches: bool | None = None
    one_file_system: bool | None = None
    no_scan: bool | None = None
    check_enabled: bool | None = None

    @field_validator("name", "source_label", "destination_label")
    @classmethod
    def validate_path_labels(cls, v: str | None, info: ValidationInfo) -> str | None:
        return v if v is None else validate_label(v, info.field_name or "value")


class RunSummarySchema(BaseModel):
    """Compact run record — excludes large output text fields."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    kind: str = "backup"
    status: str
    reason: str | None = None
    triggered_by: str
    started_at: UTCDateTime
    finished_at: UTCDateTime | None = None
    duration_seconds: int | None = None
    snapshot_id: str | None = None
    files_new: int | None = None
    files_changed: int | None = None
    files_unmodified: int | None = None
    dirs_new: int | None = None
    dirs_changed: int | None = None
    dirs_unmodified: int | None = None
    data_added_bytes: int | None = None
    data_added_packed_bytes: int | None = None
    total_bytes_processed: int | None = None
    prune_status: str | None = None
    prune_bytes_freed: int | None = None
    prune_bytes_repacked: int | None = None
    prune_bytes_remaining: int | None = None
    prune_bytes_remaining_unused: int | None = None
    prune_packs_removed: int | None = None
    prune_packs_repacked: int | None = None
    check_status: str | None = None
    job_name: str | None = None


class SnapshotResponse(BaseModel):
    """Snapshot record sourced live from restic."""

    snapshot_id: str
    snapshot_time: UTCDateTime
    hostname: str
    paths: list[str]
    tags: list[str] | None = None
    size_bytes: int | None = None


class JobResponse(BaseModel):
    """Full job record returned by job endpoints (`restic_password` always None)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    source_label: str
    destination_label: str
    restic_password: None = None
    schedule_type: str
    schedule_value: str
    enabled: bool

    retain_keep_last: int | None = None
    retain_keep_hourly: int | None = None
    retain_keep_daily: int | None = None
    retain_keep_weekly: int | None = None
    retain_keep_monthly: int | None = None
    retain_keep_yearly: int | None = None
    retain_keep_within: str | None = None
    retain_keep_within_hourly: str | None = None
    retain_keep_within_daily: str | None = None
    retain_keep_within_weekly: str | None = None
    retain_keep_within_monthly: str | None = None
    retain_keep_within_yearly: str | None = None

    exclude_patterns: list[str] | None = None
    exclude_caches: bool = False
    exclude_if_present: list[str] | None = None
    one_file_system: bool = False
    no_scan: bool = False
    tags: list[str] | None = None
    compression: str | None = None
    pack_size: int | None = None
    read_concurrency: int | None = None
    timeout_hours: int | None = None

    check_enabled: bool = False
    check_mode: str | None = None
    check_subset_percent: int | None = None
    check_timeout_hours: int | None = None

    created_at: UTCDateTime
    updated_at: UTCDateTime

    # From repository.build_repo_path, so the delete dialog names the folder
    # its "also delete the repository" checkbox would erase without the
    # frontend rebuilding the layout itself.
    repository_path: str

    next_run_time: UTCDateTime | None = None
    last_run: RunSummarySchema | None = None


class JobCommandResponse(BaseModel):
    """One restic command generated for the Job detail Commands tab."""

    step: str
    title: str
    description: str
    group: str
    runs: bool
    condition: str | None = None
    env: dict[str, str]
    argv: list[str]
    command: str | None = None


class RestoreInstructionsResponse(BaseModel):
    """Shell-quoted manual restore commands for the Job detail Restore card."""

    repository_folder: str
    repository_contents: list[str]
    drive_marker: str
    destination_label: str
    destination_path: str
    repository_path: str
    snapshot_path: str
    drive_placeholder: str
    target_placeholder: str
    compose_mapping: str
    restore_root: str
    restore_root_mounted: bool
    linux_commands: list[str]
    desktop_commands: list[str]
    container_commands: list[str]


class LockInfo(BaseModel):
    """One restic lock described for the operator."""

    id: str
    short_id: str
    created_at: UTCDateTime | None = None
    age_seconds: int | None = None
    hostname: str | None = None
    username: str | None = None
    pid: int | None = None
    exclusive: bool | None = None


class UnlockResponse(BaseModel):
    """Locks removed vs remaining around `restic unlock --remove-all`."""

    removed: list[LockInfo]
    remaining: list[LockInfo]
    output: str


class JobCheckRequest(BaseModel):
    """Payload to trigger a manual integrity check."""

    check_mode: CheckMode = CheckMode.structural
    check_subset_percent: SubsetPercent = None
    timeout_hours: TimeoutHours = None

    @model_validator(mode="after")
    def validate_subset_percent(self) -> "JobCheckRequest":
        if self.check_mode == CheckMode.subset and self.check_subset_percent is None:
            raise ValueError(
                "check_subset_percent is required when check_mode is 'subset'"
            )
        return self


class TriggerRunResponse(BaseModel):
    run_id: str


class JobToggleResponse(BaseModel):
    id: str
    enabled: bool
