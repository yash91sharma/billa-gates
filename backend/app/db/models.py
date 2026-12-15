import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, defer, mapped_column, relationship

from app.core.time import utcnow_naive

# Kept as an internal alias for backwards-compatible imports.
_utcnow = utcnow_naive


class Base(DeclarativeBase):
    pass


class ScheduleType(str, Enum):
    cron = "cron"
    interval = "interval"


class RunStatus(str, Enum):
    running = "running"
    success = "success"
    warning = "warning"
    failed = "failed"
    skipped = "skipped"
    canceled = "canceled"


class RunReason(str, Enum):
    overlapping_run = "overlapping_run"
    container_restart = "container_restart"
    user_canceled = "user_canceled"


class TriggeredBy(str, Enum):
    scheduler = "scheduler"
    manual = "manual"


class RunKind(str, Enum):
    """Discriminator for the kind of work a BackupRun row represents.

    `backup` rows record the full backup pipeline (the original behavior).
    `prune` rows record a standalone `restic prune` invocation — pulled out
    of the backup pipeline (gaps.md H1) because prune is the heaviest restic
    operation and bundling it made every backup window unpredictable.
    """

    backup = "backup"
    prune = "prune"
    check = "check"


class PruneStatus(str, Enum):
    passed = "passed"
    failed = "failed"
    skipped = "skipped"


class CheckStatus(str, Enum):
    passed = "passed"
    failed = "failed"
    skipped = "skipped"


class CheckMode(str, Enum):
    structural = "structural"
    subset = "subset"
    full = "full"


class CompressionMode(str, Enum):
    """zstd modes accepted by `restic backup --compression`.

    `fastest` and `better` were added in restic 0.19.0 — a pre-0.19 binary
    rejects them outright ("invalid compression mode"), which would fail every
    run for a job set to one, so they are floored by the image's
    RESTIC_VERSION. Members are appended rather than reordered to keep the set
    aligned with migration 002's declaration.
    """

    auto = "auto"
    max = "max"
    off = "off"
    fastest = "fastest"
    better = "better"


class BackupJob(Base):
    __tablename__ = "backup_jobs"

    # (destination_label, name) is the repository's on-disk address
    # (/destinations/<destination_label>/<name>), so two jobs sharing it would
    # silently write into one repo. The API layer additionally rejects
    # case-only collisions, which this constraint cannot see but a
    # case-insensitive filesystem (SMB, default APFS) would.
    __table_args__ = (
        UniqueConstraint(
            "destination_label", "name", name="uq_backup_jobs_destination_name"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_label: Mapped[str] = mapped_column(String(64), nullable=False)
    destination_label: Mapped[str] = mapped_column(String(64), nullable=False)
    restic_password: Mapped[str] = mapped_column(String, nullable=False)
    schedule_type: Mapped[ScheduleType] = mapped_column(
        SAEnum(ScheduleType), nullable=False
    )
    schedule_value: Mapped[str] = mapped_column(String, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    retain_keep_last: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_hourly: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_daily: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_weekly: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_monthly: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_yearly: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_keep_within: Mapped[str | None] = mapped_column(String, nullable=True)
    retain_keep_within_hourly: Mapped[str | None] = mapped_column(String, nullable=True)
    retain_keep_within_daily: Mapped[str | None] = mapped_column(String, nullable=True)
    retain_keep_within_weekly: Mapped[str | None] = mapped_column(String, nullable=True)
    retain_keep_within_monthly: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    retain_keep_within_yearly: Mapped[str | None] = mapped_column(String, nullable=True)

    exclude_patterns: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    exclude_caches: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exclude_if_present: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    one_file_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    no_scan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    compression: Mapped[CompressionMode | None] = mapped_column(
        SAEnum(CompressionMode), nullable=True
    )
    pack_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    read_concurrency: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)

    check_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    check_mode: Mapped[CheckMode | None] = mapped_column(
        SAEnum(CheckMode), nullable=True
    )
    check_subset_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    check_timeout_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # passive_deletes: backup_runs.job_id is ON DELETE CASCADE, so the database
    # removes a deleted job's runs. Without it the ORM first loads every run —
    # output columns included — and deletes them one row at a time.
    runs: Mapped[list["BackupRun"]] = relationship(
        "BackupRun",
        back_populates="job",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class BackupRun(Base):
    __tablename__ = "backup_runs"
    __table_args__ = (
        Index("ix_backup_runs_job_id_started_at", "job_id", "started_at"),
        Index("ix_backup_runs_started_at", "started_at"),
        Index("ix_backup_runs_status", "status"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("backup_jobs.id", ondelete="CASCADE"), nullable=False
    )
    # `kind` distinguishes backup runs from prune/check runs so they can share
    # this table (gaps.md H1). Prune runs ignore backup-specific stats columns
    # (files_*, dirs_*, data_added_*, snapshot_id) and populate prune_* stats
    # from `restic prune --json` alongside status + timing + prune_error_output.
    kind: Mapped[RunKind] = mapped_column(
        SAEnum(RunKind), nullable=False, default=RunKind.backup
    )
    status: Mapped[RunStatus] = mapped_column(SAEnum(RunStatus), nullable=False)
    reason: Mapped[RunReason | None] = mapped_column(SAEnum(RunReason), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    files_new: Mapped[int | None] = mapped_column(Integer, nullable=True)
    files_changed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    files_unmodified: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dirs_new: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dirs_changed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dirs_unmodified: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_added_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    data_added_packed_bytes: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    total_bytes_processed: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    backup_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    prune_status: Mapped[PruneStatus | None] = mapped_column(
        SAEnum(PruneStatus), nullable=True
    )
    prune_error_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    prune_bytes_freed: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    prune_bytes_repacked: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    prune_bytes_remaining: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    prune_bytes_remaining_unused: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    prune_packs_removed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prune_packs_repacked: Mapped[int | None] = mapped_column(Integer, nullable=True)
    check_status: Mapped[CheckStatus | None] = mapped_column(
        SAEnum(CheckStatus), nullable=True
    )
    check_error_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[TriggeredBy] = mapped_column(
        SAEnum(TriggeredBy), nullable=False
    )

    job: Mapped["BackupJob"] = relationship("BackupJob", back_populates="runs")


# Load options for summary queries (dashboard, job list, job runs) so large
# output text blobs are never read from SQLite just to be dropped by Pydantic.
RUN_SUMMARY_LOAD_OPTIONS = (
    defer(BackupRun.backup_output),
    defer(BackupRun.error_output),
    defer(BackupRun.prune_error_output),
    defer(BackupRun.check_error_output),
)


class AppSettings(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    notify_on_start: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_on_success: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    notify_on_failure: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    notify_on_warning: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    notify_on_verification: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    restic_version: Mapped[str | None] = mapped_column(String, nullable=True)
    default_job_timeout_hours: Mapped[int] = mapped_column(
        Integer, nullable=False, default=24
    )
    # Cap on rows kept in `backup_runs` per job — older rows are trimmed
    # oldest-first after each run finishes. Does not affect restic snapshots.
    keep_last_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    # When True, `restic unlock` runs before every backup so a stale lock left
    # by an abrupt termination (container OOM, host reboot) doesn't break all
    # future backups for the job. Defaults True because this is a single-tenant
    # deployment — no other writer can hold a legitimate lock.
    auto_unlock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_timeout_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=600
    )


ADMIN_ID = 1


class Admin(Base):
    """Single-admin credentials, TOTP secret, and WebAuthn user handle."""

    __tablename__ = "admin"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=ADMIN_ID)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    totp_secret: Mapped[str] = mapped_column(String(512), nullable=False)
    last_totp_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passkey_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )


class AuthSession(Base):
    """Per-tab split-token session bound to an HttpOnly browser cookie."""

    __tablename__ = "auth_session"
    __table_args__ = (Index("ix_auth_session_expires_at", "expires_at"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    browser_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Passkey(Base):
    """Registered WebAuthn / FIDO2 credential for 1-tap passkey login."""

    __tablename__ = "passkey"
    __table_args__ = (Index("ix_passkey_rp_id", "rp_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    credential_id: Mapped[str] = mapped_column(
        String(1024), nullable=False, unique=True
    )
    public_key: Mapped[str] = mapped_column(String(2048), nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rp_id: Mapped[str] = mapped_column(String(255), nullable=False)
    transports: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    backed_up: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class VapidConfig(Base):
    """Singleton P-256 VAPID keypair for Web Push (RFC 8292)."""

    __tablename__ = "vapid_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    public_key: Mapped[str] = mapped_column(String(256), nullable=False)
    private_key: Mapped[str] = mapped_column(String(512), nullable=False)


class PushSubscription(Base):
    """Subscribed browser/PWA Web Push device (fields sealed with BG_SECRET_KEY)."""

    __tablename__ = "push_subscription"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    endpoint: Mapped[str] = mapped_column(String(4096), nullable=False)
    p256dh: Mapped[str] = mapped_column(String(1024), nullable=False)
    auth: Mapped[str] = mapped_column(String(512), nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )
