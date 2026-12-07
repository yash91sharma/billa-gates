"""Pure parsers for restic command outputs (locks, snapshot timestamps, newest)."""

import json
import re
from datetime import datetime, timezone
from typing import Any, TypedDict

from app.core.logging import get_logger, log_call

logger = get_logger(__name__)

# `restic list locks` prints one 64-char hex id per line. Matching the shape
# rather than taking every line keeps a stray diagnostic on stdout from
# becoming a phantom lock in the UI.
_LOCK_ID_RE = re.compile(r"^[0-9a-f]{64}$")


class LockDetails(TypedDict):
    id: str
    short_id: str
    created_at: datetime | None
    hostname: str | None
    username: str | None
    pid: int | None
    exclusive: bool | None


@log_call
def parse_lock_ids(stdout: str) -> list[str]:
    """The lock ids in a `restic list locks` response, in restic's order."""
    return [
        line.strip()
        for line in stdout.splitlines()
        if _LOCK_ID_RE.fullmatch(line.strip())
    ]


def _parse_snapshot_time(value: object) -> datetime | None:
    """Parse restic's snapshot `time` field into an aware UTC datetime.

    Returns None for anything unparseable so the caller can fall back rather
    than fail.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@log_call
def parse_lock_details(lock_id: str, stdout: str) -> LockDetails:
    """One lock described for the operator: who holds it, since when, and
    whether it blocks everything or only writers. Never raises.
    """
    info: LockDetails = {
        "id": lock_id,
        "short_id": lock_id[:8],
        "created_at": None,
        "hostname": None,
        "username": None,
        "pid": None,
        "exclusive": None,
    }
    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError, TypeError, ValueError:
        return info
    if not isinstance(raw, dict):
        return info

    info["created_at"] = _parse_snapshot_time(raw.get("time"))
    hostname = raw.get("hostname")
    if isinstance(hostname, str) and hostname:
        info["hostname"] = hostname
    username = raw.get("username")
    if isinstance(username, str) and username:
        info["username"] = username
    # bool is a subclass of int, so the pid check must exclude it explicitly.
    pid = raw.get("pid")
    if isinstance(pid, int) and not isinstance(pid, bool):
        info["pid"] = pid
    exclusive = raw.get("exclusive")
    if isinstance(exclusive, bool):
        info["exclusive"] = exclusive
    return info


@log_call
def _newest_snapshot(snapshots: list[Any]) -> dict[str, Any] | None:
    """The most recent snapshot in a `restic snapshots --latest 1` response."""
    if len(snapshots) > 1:
        logger.debug(
            "parent lookup: %d snapshot group(s) returned, selecting newest",
            len(snapshots),
        )

    newest: dict[str, Any] | None = None
    newest_moment: datetime | None = None
    fallback: dict[str, Any] | None = None

    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        fallback = snapshot
        moment = _parse_snapshot_time(snapshot.get("time"))
        if moment is None:
            continue
        # >= keeps restic's own ordering as the tie-break for identical stamps.
        if newest_moment is None or moment >= newest_moment:
            newest, newest_moment = snapshot, moment

    if newest is not None:
        return newest
    if fallback is not None:
        logger.warning(
            "parent lookup: no snapshot carried a readable 'time'; "
            "falling back to the last row restic returned"
        )
    return fallback
