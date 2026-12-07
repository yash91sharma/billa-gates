"""Pure restic command-line argv and environment builders.

Every restic command's argv is assembled here and nowhere else, so the Job
detail page command preview (`app/services/job_commands.py`) and the live
execution wrappers (`app/services/restic.py`) cannot drift apart.
"""

import os
from typing import Any, TypedDict

from app.core.logging import log_call

RESTIC_BIN: str = "restic"


class BackupOptions(TypedDict, total=False):
    exclude_patterns: list[str]
    exclude_caches: bool
    exclude_if_present: list[str]
    one_file_system: bool
    no_scan: bool
    tags: list[str]
    compression: str
    pack_size: int
    read_concurrency: int


class RetentionOptions(TypedDict, total=False):
    retain_keep_last: int
    retain_keep_hourly: int
    retain_keep_daily: int
    retain_keep_weekly: int
    retain_keep_monthly: int
    retain_keep_yearly: int
    retain_keep_within: str
    retain_keep_within_hourly: str
    retain_keep_within_daily: str
    retain_keep_within_weekly: str
    retain_keep_within_monthly: str
    retain_keep_within_yearly: str


# Retention kwargs -> `restic forget` flags. The only place the mapping lives.
FORGET_FLAG_MAP: dict[str, str] = {
    "retain_keep_last": "--keep-last",
    "retain_keep_hourly": "--keep-hourly",
    "retain_keep_daily": "--keep-daily",
    "retain_keep_weekly": "--keep-weekly",
    "retain_keep_monthly": "--keep-monthly",
    "retain_keep_yearly": "--keep-yearly",
    "retain_keep_within": "--keep-within",
    "retain_keep_within_hourly": "--keep-within-hourly",
    "retain_keep_within_daily": "--keep-within-daily",
    "retain_keep_within_weekly": "--keep-within-weekly",
    "retain_keep_within_monthly": "--keep-within-monthly",
    "retain_keep_within_yearly": "--keep-within-yearly",
}


@log_call
def build_restic_env_overrides(repo_path: str, password: str) -> dict[str, str]:
    """The environment variables every restic command is given, on top of the
    inherited process environment.
    """
    return {
        "RESTIC_REPOSITORY": repo_path,
        "RESTIC_PASSWORD": password,
        "RESTIC_CACHE_DIR": os.environ.get(
            "RESTIC_CACHE_DIR", "/app/data/restic-cache"
        ),
    }


def build_version_args() -> list[str]:
    """argv for the startup version probe (the only command needing no repo)."""
    return [RESTIC_BIN, "version"]


def build_cat_config_args() -> list[str]:
    """argv for the repo/password verification step."""
    return [RESTIC_BIN, "cat", "config"]


def build_init_args() -> list[str]:
    """argv for repository provisioning (job creation only, never a run)."""
    return [RESTIC_BIN, "init"]


def build_snapshots_args() -> list[str]:
    """argv for listing every snapshot in the repo (the Snapshots tab)."""
    return [RESTIC_BIN, "snapshots", "--json", "--no-lock"]


def build_latest_snapshot_args() -> list[str]:
    """argv for the parent-snapshot lookup."""
    return [RESTIC_BIN, "snapshots", "--latest", "1", "--json", "--no-lock"]


def build_unlock_args(*, remove_all: bool = False) -> list[str]:
    """argv for lock removal — stale-only by default, every lock with `remove_all`."""
    args = [RESTIC_BIN, "unlock"]
    if remove_all:
        args.append("--remove-all")
    return args


def build_list_locks_args() -> list[str]:
    """argv for enumerating the repository's lock ids."""
    return [RESTIC_BIN, "list", "locks", "--no-lock"]


def build_cat_lock_args(lock_id: str) -> list[str]:
    """argv for one lock's metadata (who holds it, since when, exclusive?)."""
    return [RESTIC_BIN, "cat", "lock", lock_id, "--no-lock"]


def build_prune_args() -> list[str]:
    """argv for a standalone prune (no retention flags — see restic_forget)."""
    return [RESTIC_BIN, "prune"]


def build_check_args(mode: str, subset_percent: int | str | None) -> list[str]:
    """argv for an integrity check. `structural` needs no extra flag."""
    args: list[str] = [RESTIC_BIN, "check"]
    if mode == "full":
        args.append("--read-data")
    elif mode == "subset" and subset_percent is not None:
        args.append(f"--read-data-subset={subset_percent}%")
    return args


def build_backup_args(
    source_path: str,
    *,
    parent_snapshot_id: str | None = None,
    **kwargs: Any,
) -> list[str]:
    """argv for `restic backup`, assembled from a job's options."""
    args: list[str] = [
        RESTIC_BIN,
        "backup",
        "--host",
        "billa-gates",
    ]

    if parent_snapshot_id:
        args.extend(["--parent", parent_snapshot_id])

    if kwargs.get("exclude_patterns"):
        for pattern in kwargs["exclude_patterns"]:
            args.extend(["--exclude", pattern])

    if kwargs.get("exclude_caches"):
        args.append("--exclude-caches")

    if kwargs.get("exclude_if_present"):
        for file in kwargs["exclude_if_present"]:
            args.extend(["--exclude-if-present", file])

    if kwargs.get("one_file_system"):
        args.append("--one-file-system")

    if kwargs.get("no_scan"):
        args.append("--no-scan")

    if kwargs.get("tags"):
        for tag in kwargs["tags"]:
            args.extend(["--tag", tag])

    if kwargs.get("compression"):
        args.extend(["--compression", kwargs["compression"]])

    if kwargs.get("pack_size"):
        args.extend(["--pack-size", str(kwargs["pack_size"])])

    if kwargs.get("read_concurrency"):
        args.extend(["--read-concurrency", str(kwargs["read_concurrency"])])

    args.append("--json")
    args.append(source_path)
    return args


def build_forget_args(**retention_flags: Any) -> list[str]:
    """argv for `restic forget` with the job's retention policy."""
    args: list[str] = [
        RESTIC_BIN,
        "forget",
        "--group-by",
        "",
    ]

    for kwarg_name, flag_name in FORGET_FLAG_MAP.items():
        if kwarg_name in retention_flags and retention_flags[kwarg_name] is not None:
            args.extend([flag_name, str(retention_flags[kwarg_name])])

    return args
