"""Pure parsers and formatters turning restic output into BackupRun text columns.

Invariants: nothing here raises, and every rendered output is bounded.
"""

import json
import re
from collections.abc import Sequence

from app.core.logging import get_logger

logger = get_logger(__name__)

FAILED_ITEM_PARSE_LIMIT: int = 200
MAX_REPORTED_FAILED_ITEMS: int = 50
MESSAGE_TALLY_THRESHOLD: int = 5
MAX_STDERR_TAIL_CHARS: int = 4000

RETENTION_SKIPPED_PARTIAL_NOTE: str = (
    "Retention (restic forget) was not applied because this backup was partial: "
    "some files could not be read, and an incomplete snapshot must not be "
    "allowed to push a complete one out of the retention policy. The snapshot "
    "itself was saved and nothing was deleted. Retention runs again after a "
    "backup that reads everything — until then this repository keeps growing, "
    "so fix the unreadable items above."
)

NO_EXIT_CODE: int = -1

_EXIT_CODE_MEANINGS: dict[int, str] = {
    1: "restic reported a general error",
    10: "the repository was not found at that path",
    11: "the repository is locked by another process",
    12: "the repository password was not accepted",
}

# Exit code 3 is subcommand-specific (verified against restic 0.20.0 `--help`).
_COMMAND_EXIT_3_MEANINGS: dict[str, str] = {
    "backup": "some files could not be read; the snapshot was still written",
    "forget": "one or more snapshots could not be removed",
}


def describe_restic_failure(
    operation: str, rc: int, reason: str = "", *, command: str = ""
) -> str:
    """One-line headline for a failed restic step (also leads push alerts)."""
    if rc == NO_EXIT_CODE:
        detail = reason.strip() or "restic produced no exit code and no message"
        return f"{operation} did not complete — {detail}"
    meaning = (
        _COMMAND_EXIT_3_MEANINGS.get(command)
        if rc == 3
        else _EXIT_CODE_MEANINGS.get(rc)
    )
    explanation = f" — {meaning}" if meaning else ""
    return f"{operation} failed with restic exit code {rc}{explanation}."


def failure_slug(rc: int) -> str:
    """Greppable log token matching `describe_restic_failure`."""
    return "no_exit_code" if rc == NO_EXIT_CODE else f"exit_code_{rc}"


def format_step_error(
    operation: str, rc: int, stderr: str, *, command: str = ""
) -> str:
    """Format a non-backup step's error column: headline plus a stderr tail.

    The stderr reaching here is read whole by `communicate()`, and a damaged
    repository makes `restic check --read-data` print an error per bad pack,
    so only the tail is kept — restic's verdict is its last line.
    """
    parts = [describe_restic_failure(operation, rc, stderr, command=command)]
    text = stderr.strip()
    if rc != NO_EXIT_CODE and text:
        parts.append("")
        if len(text) > MAX_STDERR_TAIL_CHARS:
            omitted = len(text) - MAX_STDERR_TAIL_CHARS
            parts.append(
                f"... {omitted} earlier character(s) of restic's output omitted; "
                f"the last {MAX_STDERR_TAIL_CHARS} follow:"
            )
            text = text[-MAX_STDERR_TAIL_CHARS:]
        parts.append(text)
    return "\n".join(parts)


class FailedItem(str):
    """Rendered failure string carrying structured `(path, message)` for tallying."""

    message: str
    path: str

    def __new__(cls, *, item: str, message: str, phases: list[str]) -> "FailedItem":
        suffix = f" [{', '.join(phases)}]" if phases else ""
        rendered = f"{item}: {message}{suffix}" if item else f"{message}{suffix}"
        obj = super().__new__(cls, rendered)
        obj.message = message
        obj.path = item
        return obj


def extract_failed_items(
    *streams: str, limit: int = FAILED_ITEM_PARSE_LIMIT
) -> list[str]:
    """Extract deduplicated per-item error entries from restic `--json` streams.

    Pass stderr first (restic emits `message_type=error` lines on stderr).
    """
    collected: dict[tuple[str, str], list[str]] = {}
    for stream in streams:
        for line in stream.split("\n"):
            if len(collected) >= limit:
                break
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("message_type") != "error":
                continue
            err = obj.get("error", {})
            raw_msg = err.get("message") if isinstance(err, dict) else err
            msg = "" if raw_msg is None else str(raw_msg)
            item = str(obj.get("item") or "")
            if not item and not msg:
                continue
            phases = collected.setdefault((item, msg), [])
            during = obj.get("during")
            if during and during not in phases:
                phases.append(str(during))

    return [
        FailedItem(item=item, message=msg, phases=phases)
        for (item, msg), phases in collected.items()
    ]


def _at_least_suffix(count: int) -> str:
    return "+" if count >= FAILED_ITEM_PARSE_LIMIT else ""


def _message_signature(message: str) -> str:
    """Return the trailing errno phrase after the final `': '` (strip embedded path)."""
    _, separator, tail = message.rpartition(": ")
    return tail if separator and tail else message


def _tally_by_message(failed_items: Sequence[str]) -> list[str]:
    """Collapse repeated causes (>= MESSAGE_TALLY_THRESHOLD) into one tally line."""
    groups: dict[str, list[FailedItem]] = {}
    for entry in failed_items:
        if isinstance(entry, FailedItem):
            groups.setdefault(_message_signature(entry.message), []).append(entry)

    rendered: list[str] = []
    tallied: set[str] = set()
    suffix = _at_least_suffix(len(failed_items))
    for entry in failed_items:
        if not isinstance(entry, FailedItem):
            rendered.append(entry)
            continue
        signature = _message_signature(entry.message)
        group = groups[signature]
        if len(group) < MESSAGE_TALLY_THRESHOLD:
            rendered.append(entry)
            continue
        if signature in tallied:
            continue
        tallied.add(signature)
        rendered.append(f"{len(group)}{suffix} × {signature} (first: {group[0].path})")
    return rendered


def render_failed_items(failed_items: Sequence[str]) -> list[str]:
    """Tally and cap failed item lines to `MAX_REPORTED_FAILED_ITEMS`."""
    tallied = _tally_by_message(failed_items)
    lines = tallied[:MAX_REPORTED_FAILED_ITEMS]
    hidden = len(tallied) - len(lines)
    if hidden > 0:
        lines.append(f"... and {hidden}{_at_least_suffix(len(failed_items))} more")
    return lines


_OPEN_FILE_LIMIT_RE = re.compile(r"too many open files", re.IGNORECASE)
_SYSTEM_FILE_LIMIT_RE = re.compile(r"too many open files in system", re.IGNORECASE)

_ENFILE_NOTE: str = (
    "This run ran out of file descriptors on the HOST, not in this container. "
    '"too many open files in system" is errno ENFILE — the host\'s system-wide '
    "open-file table — so raising this container's `nofile` ulimit will not "
    "help.\n"
    "\n"
    "What does, in order:\n"
    "  1. Back up fewer files. A source holding hundreds of thousands of small "
    "generated files (a photo app's thumbnails, transcodes, a build cache) is "
    "what exhausts the table. Exclude the directories whose contents the "
    "application can rebuild.\n"
    "  2. Turn on 'Skip pre-scan' (no-scan) for this job. restic runs its "
    "size-estimate scan concurrently with the backup, so it walks the whole "
    "tree twice; the second walk buys only the progress percentage.\n"
    "  3. Raise the host's limit — on macOS that is `kern.maxfiles`. Note that "
    "a folder shared into a Linux container from macOS goes through a "
    "file-sharing bridge that holds a descriptor per file it has looked at, so "
    "the source's file count lands on the host's table. Mounting the share "
    "inside the container instead takes that bridge out of the path.\n"
    "  4. Avoid backing up a tree while another application is actively writing "
    "to it."
)

_EMFILE_NOTE: str = (
    "This run ran out of file descriptors. "
    '"too many open files" (without "in system") is this process\'s own limit, '
    "so raising the container's `nofile` ulimit is the fix — `--ulimit "
    "nofile=1048576` on `docker run`, or a `ulimits:` block in compose. "
    "Reducing the job's read concurrency lowers the demand in the meantime."
)


def diagnose_open_file_limit(*texts: str) -> str:
    """Distinguish host ENFILE (`... in system`) from process EMFILE, or return ''."""
    joined = "\n".join(texts)
    if not _OPEN_FILE_LIMIT_RE.search(joined):
        return ""
    return _ENFILE_NOTE if _SYSTEM_FILE_LIMIT_RE.search(joined) else _EMFILE_NOTE


def format_partial_backup_error(failed_items: list[str], stderr: str) -> str:
    """Format `error_output` for an rc=3 (partial) backup."""
    count = len(failed_items)
    diagnosis = diagnose_open_file_limit(stderr, *failed_items)
    if count:
        parts = [
            f"Partial backup: {count}{_at_least_suffix(count)} item(s) could "
            f"not be read; the snapshot was still saved."
        ]
        if diagnosis:
            parts.extend(("", diagnosis, ""))
        parts.extend(render_failed_items(failed_items))
        return "\n".join(parts)

    parts = [
        "Partial backup: some files could not be read; the snapshot was still saved."
    ]
    if diagnosis:
        parts.extend(("", diagnosis))
    if tail := stderr.strip():
        parts.extend(("", "restic stderr:", tail[-MAX_STDERR_TAIL_CHARS:]))
    return "\n".join(parts)


def format_scan_errors(failed_items: list[str]) -> str:
    """Format `error_output` for an rc=0 backup that reported scan errors on stderr."""
    if not failed_items:
        return ""
    count = len(failed_items)
    parts = [
        f"Backup completed, but restic could not read {count}"
        f"{_at_least_suffix(count)} item(s) while sizing the source. restic "
        "reports these and keeps going, so the exit code was still 0.",
        "",
        "The snapshot was saved and every file restic could see was archived. "
        "What is affected is the estimate: the file count, size and percentage "
        "shown while this run was in flight were computed against an "
        "under-counted source. Check the item(s) below on the mount — a share "
        "that cannot list a directory once may be failing intermittently.",
        "",
    ]
    if diagnosis := diagnose_open_file_limit(*failed_items):
        parts.extend((diagnosis, ""))
    parts.extend(render_failed_items(failed_items))
    return "\n".join(parts)


def format_backup_error(rc: int, json_errors: list[str], stderr: str) -> str:
    """Format `error_output` for a failed backup run."""
    parts = [describe_restic_failure("Backup", rc, stderr, command="backup")]
    if diagnosis := diagnose_open_file_limit(stderr, *json_errors):
        parts.extend(("", diagnosis))
    if rc != NO_EXIT_CODE and stderr.strip():
        parts.extend(("", stderr.strip()))
    if json_errors:
        parts.extend(("", "Per-file errors:", *render_failed_items(json_errors)))
    return "\n".join(parts)


def filter_backup_output(backup_stdout: str) -> str:
    """Strip restic JSON `status` lines before persisting `backup_output`."""
    kept: list[str] = []
    for line in backup_stdout.split("\n"):
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                kept.append(line)
                continue
            if obj.get("message_type") == "status":
                continue
        kept.append(line)
    return "\n".join(kept)
