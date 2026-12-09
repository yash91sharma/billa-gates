"""Restic repository layout, provisioning, and guarded removal.

Single source of truth for repository paths: `/destinations/<destination_label>/<name>`.
"""

import asyncio
import os
import shutil
from enum import Enum

from app.core import fs
from app.core.logging import get_logger, log_call
from app.services import restic

logger = get_logger(__name__)

DESTINATIONS_ROOT: str = "/destinations"

RESTIC_RC_REPO_NOT_FOUND: int = 10
RESTIC_RC_LOCK_FAILED: int = 11
RESTIC_RC_WRONG_PASSWORD: int = 12

PROVISION_TIMEOUT_SECONDS: int = 60

_REPO_MARKER = "config"
_PROBE_TIMED_OUT = object()


class RepositoryError(Exception):
    """Raised when a repository operation is refused as unsafe."""


class RepoProbe(str, Enum):
    ok = "ok"
    wrong_password = "wrong_password"  # noqa: S105
    not_a_repo = "not_a_repo"
    unreachable = "unreachable"


class RepoOutcome(str, Enum):
    adopted = "adopted"
    initialized = "initialized"
    wrong_password = "wrong_password"  # noqa: S105
    init_failed = "init_failed"
    unreachable = "unreachable"


@log_call
def build_repo_path(destination_label: str, name: str) -> str:
    """Return `/destinations/<destination_label>/<name>`."""
    return f"{DESTINATIONS_ROOT}/{destination_label}/{name}"


@log_call
async def probe_repository(
    repo_path: str,
    password: str,
    timeout_seconds: int = PROVISION_TIMEOUT_SECONDS,
) -> tuple[RepoProbe, str]:
    """Classify `repo_path` via `restic cat config` (returns `(probe, stderr)`)."""
    rc, _, stderr = await restic.restic_cat_config(repo_path, password, timeout_seconds)
    if rc == 0:
        return RepoProbe.ok, ""
    if rc == RESTIC_RC_WRONG_PASSWORD:
        return RepoProbe.wrong_password, stderr
    if rc == RESTIC_RC_REPO_NOT_FOUND:
        return RepoProbe.not_a_repo, stderr
    return RepoProbe.unreachable, stderr


@log_call
async def ensure_repository(
    repo_path: str,
    password: str,
    timeout_seconds: int = PROVISION_TIMEOUT_SECONDS,
) -> tuple[RepoOutcome, str]:
    """Adopt an existing repo or initialize a new one (only on definitive rc=10)."""
    probe, detail = await probe_repository(repo_path, password, timeout_seconds)

    if probe is RepoProbe.ok:
        logger.info("repo=%s adopted existing repository", repo_path)
        return RepoOutcome.adopted, detail
    if probe is RepoProbe.wrong_password:
        return RepoOutcome.wrong_password, detail
    if probe is RepoProbe.unreachable:
        return RepoOutcome.unreachable, detail

    logger.info("repo=%s not found, initializing", repo_path)
    rc, _, stderr = await restic.restic_init(repo_path, password, timeout_seconds)
    if rc != 0:
        return RepoOutcome.init_failed, stderr

    logger.info("repo=%s initialized", repo_path)
    return RepoOutcome.initialized, ""


@log_call
def _assert_safe_repo_path(repo_path: str) -> str:
    """Normalize `repo_path` and verify it is exactly `<root>/<label>/<name>`."""
    root = os.path.normpath(DESTINATIONS_ROOT)
    normalized = os.path.normpath(repo_path)
    relative = os.path.relpath(normalized, root)
    parts = relative.split(os.sep)

    if relative.startswith("..") or len(parts) != 2 or not all(parts):
        raise RepositoryError(
            f"refusing to operate on '{repo_path}': expected a path of the "
            f"form '{DESTINATIONS_ROOT}/<destination_label>/<name>'"
        )
    return normalized


@log_call
async def remove_repository(repo_path: str) -> bool:
    """Guarded delete of a job repository. Returns False if already absent."""
    normalized = _assert_safe_repo_path(repo_path)

    exists = await fs.run_probe(os.path.isdir, normalized, default=_PROBE_TIMED_OUT)
    if exists is _PROBE_TIMED_OUT:
        raise RepositoryError(
            f"refusing to delete '{repo_path}': filesystem probe timed out"
        )
    if not exists:
        logger.info("repo=%s absent, nothing to remove", normalized)
        return False

    marker = os.path.join(normalized, _REPO_MARKER)
    has_marker = await fs.run_probe(os.path.isfile, marker, default=_PROBE_TIMED_OUT)
    if has_marker is _PROBE_TIMED_OUT:
        raise RepositoryError(
            f"refusing to delete '{repo_path}': filesystem probe timed out"
        )
    if not has_marker:
        raise RepositoryError(
            f"refusing to delete '{repo_path}': not a restic repository "
            f"(no '{_REPO_MARKER}' file at its root)"
        )

    try:
        await asyncio.to_thread(shutil.rmtree, normalized)
    except OSError as exc:
        raise RepositoryError(f"failed to delete '{repo_path}': {exc}") from exc
    logger.info("repo=%s removed", normalized)
    return True
