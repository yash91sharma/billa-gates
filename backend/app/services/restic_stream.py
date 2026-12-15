"""O(1)-memory digestion of `restic backup --json` streams into readable output."""

import codecs
import json
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

# Retained-output ceiling (head + reserved tail fit inside MAX_RETAINED_OUTPUT_CHARS).
MAX_RETAINED_OUTPUT_CHARS: int = 256 * 1024
MAX_RETAINED_LINE_CHARS: int = 8 * 1024
MAX_RETAINED_TAIL_CHARS: int = 8 * 1024
_TRUNCATED_MARKER = "…<truncated>"
STREAM_CHUNK_BYTES: int = 65536

SCAN_STABLE_SECONDS: float = 30.0
STALL_SECONDS: float = 300.0


class ByteStream(Protocol):
    async def read(self, n: int = -1) -> bytes: ...


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _int_value(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _format_bytes(num_bytes: object) -> str | None:
    value = _number(num_bytes)
    if value is None:
        return None
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    return (
        f"{int(value)} {units[index]}" if index == 0 else f"{value:.1f} {units[index]}"
    )


def format_duration(seconds: float) -> str:
    """Format a duration in seconds as `Ns`, `Nm`, or `Nh Mm`."""
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m"
    return f"{total // 3600}h {(total % 3600) // 60}m"


def _format_eta(seconds: object) -> str | None:
    value = _number(seconds)
    return f"eta {format_duration(value)}" if value is not None and value > 0 else None


def _format_rate(bytes_done: float | None, seconds_elapsed: float | None) -> str:
    if not bytes_done or not seconds_elapsed or seconds_elapsed < 1:
        return ""
    rendered = _format_bytes(bytes_done / seconds_elapsed)
    return f"{rendered}/s avg" if rendered else ""


class ScanState:
    """Track restic's concurrent scan pass across `status` lines.

    Percentage is withheld until either restic reports an ETA (proof of
    `scanFinished`, sticky) or totals stay unchanged for `SCAN_STABLE_SECONDS`
    (revocable if totals later grow). Never raises.
    """

    def __init__(self) -> None:
        self.finished: bool = False
        self._finished_by_eta: bool = False
        self.exceeded: bool = False
        self._totals: tuple[float, float] | None = None
        self._totals_at: float | None = None
        self._bytes_done: float | None = None
        self._bytes_at: float | None = None
        self._elapsed: float | None = None
        self._announced: bool = False

    @property
    def has_totals(self) -> bool:
        return self._totals is not None and any(self._totals)

    @property
    def scanning(self) -> bool:
        return self.has_totals and not self.finished

    @property
    def elapsed(self) -> float | None:
        return self._elapsed

    @property
    def stalled_for(self) -> float | None:
        if self._elapsed is None or self._bytes_at is None:
            return None
        idle = self._elapsed - self._bytes_at
        return idle if idle >= STALL_SECONDS else None

    def observe(self, status: dict[str, Any]) -> None:
        elapsed = _number(status.get("seconds_elapsed"))
        if elapsed is not None:
            self._elapsed = elapsed

        if (
            not self._finished_by_eta
            and (_number(status.get("seconds_remaining")) or 0) > 0
        ):
            self._finished_by_eta = True
            self._finish(status, "restic reported an eta")

        total_files = _number(status.get("total_files"))
        total_bytes = _number(status.get("total_bytes"))
        totals = (total_files or 0.0, total_bytes or 0.0)
        if totals != self._totals:
            if self.finished and not self._finished_by_eta:
                logger.info(
                    "scan resumed after stable-totals guess; totals were provisional"
                )
                self.finished = False
            self._totals = totals
            self._totals_at = self._elapsed
        elif self._totals_at is None:
            self._totals_at = self._elapsed
        elif (
            not self.finished
            and any(totals)
            and self._elapsed is not None
            and self._elapsed - self._totals_at >= SCAN_STABLE_SECONDS
        ):
            self._finish(status, f"totals unchanged for {SCAN_STABLE_SECONDS:.0f}s")

        done = _number(status.get("bytes_done"))
        if done is not None:
            if done != self._bytes_done:
                self._bytes_done = done
                self._bytes_at = self._elapsed
            elif self._bytes_at is None:
                self._bytes_at = self._elapsed

        percent = _number(status.get("percent_done"))
        files_done = _number(status.get("files_done"))
        if (percent is not None and percent > 1.0) or (
            files_done is not None
            and total_files is not None
            and total_files > 0
            and files_done > total_files
        ):
            self.exceeded = True

    def _finish(self, status: dict[str, Any], reason: str) -> None:
        self.finished = True
        if self._announced:
            return
        self._announced = True
        logger.info(
            "scan complete: total_files=%s total_bytes=%s (%s)",
            status.get("total_files"),
            status.get("total_bytes"),
            reason,
        )


def format_progress(status: dict[str, Any], state: ScanState | None = None) -> str:
    """Format one restic `message_type=status` dict into a single progress line."""
    if state is None:
        state = ScanState()
        state.observe(status)

    parts: list[str] = []
    percent = _number(status.get("percent_done"))

    if state.scanning:
        parts.append("scanning source…")
    elif state.exceeded:
        parts.append("past scan estimate")
    elif percent is not None and _number(status.get("total_bytes")):
        parts.append(f"{percent * 100:.0f}%")

    floor = "+" if state.scanning else ""

    files_done = _int_value(status.get("files_done"))
    total_files = _int_value(status.get("total_files"))
    if files_done is not None and total_files is not None:
        parts.append(f"{files_done:,}/{total_files:,}{floor} files")
    elif files_done is not None:
        parts.append(f"{files_done:,} files")

    bytes_done = _format_bytes(status.get("bytes_done"))
    total_bytes = _format_bytes(status.get("total_bytes"))
    if bytes_done and total_bytes:
        parts.append(f"{bytes_done}/{total_bytes.replace(' ', floor + ' ', 1)}")
    elif bytes_done:
        parts.append(bytes_done)

    if state.elapsed:
        parts.append(f"{format_duration(state.elapsed)} elapsed")

    if rate := _format_rate(_number(status.get("bytes_done")), state.elapsed):
        parts.append(rate)

    # Suppress ETA when exceeded: restic's unsigned subtraction underflows.
    if not state.exceeded and (eta := _format_eta(status.get("seconds_remaining"))):
        parts.append(eta)

    if stalled := state.stalled_for:
        parts.append(f"no data read for {format_duration(stalled)}")

    if (error_count := _int_value(status.get("error_count"))) and error_count > 0:
        parts.append(f"{error_count:,} error{'' if error_count == 1 else 's'}")

    if state.exceeded:
        parts.append("restic's scan under-counted this source")

    return f"progress: {' · '.join(parts)}" if parts else "progress: running"


class BoundedOutput:
    """Fixed-size line accumulator retaining both head and a reserved tail ring."""

    def __init__(
        self,
        password: str,
        max_chars: int = MAX_RETAINED_OUTPUT_CHARS,
        tail_chars: int = MAX_RETAINED_TAIL_CHARS,
    ) -> None:
        self._password = password
        self._max_chars = max_chars
        self._tail_max = min(tail_chars, max_chars // 2)
        self._head_max = max_chars - self._tail_max
        # A cut line, marker included, must fit the tail with its newline —
        # otherwise the tail evicts it on arrival, and on a flood that is the
        # final line explaining the failure.
        self._line_max = max(min(MAX_RETAINED_LINE_CHARS, self._tail_max - 1), 0)
        self._lines: list[str] = []
        self._chars = 0
        self._dropped = 0
        self._tail: deque[str] = deque()
        self._tail_chars = 0

    def scrub(self, line: str) -> str:
        return line.replace(self._password, "") if self._password else line

    def add(self, line: str, *, force: bool = False) -> None:
        if len(line) > self._line_max:
            keep = max(self._line_max - len(_TRUNCATED_MARKER), 0)
            line = line[:keep] + _TRUNCATED_MARKER
        if force or (not self._dropped and self._chars + len(line) <= self._head_max):
            self._lines.append(line)
            self._chars += len(line) + 1
            return
        self._dropped += 1
        self._tail.append(line)
        self._tail_chars += len(line) + 1
        while self._tail and self._tail_chars > self._tail_max:
            self._tail_chars -= len(self._tail.popleft()) + 1

    def text(self, *, extra: str | None = None) -> str:
        parts = list(self._lines)
        if self._dropped:
            hidden = self._dropped - len(self._tail)
            if hidden > 0:
                parts.append(
                    f"... {hidden} more output line(s) omitted "
                    f"(retained output is capped at {self._max_chars} "
                    f"characters); the last {len(self._tail)} line(s) follow:"
                )
            parts.extend(self._tail)
        if extra:
            parts.append(extra)
        return "\n".join(parts)


class BackupOutputCollector:
    """Classify `restic backup --json` lines into a bounded run record."""

    def __init__(self, password: str) -> None:
        self._out = BoundedOutput(password)
        self.summary: dict[str, Any] | None = None
        self.scan = ScanState()
        self._last_status: dict[str, Any] | None = None
        self._progress_cache: str | None = None

    @property
    def progress(self) -> str | None:
        """Lazily format the latest status line (avoids 50Hz formatting overhead)."""
        if self._progress_cache is None and self._last_status is not None:
            self._progress_cache = format_progress(self._last_status, self.scan)
        return self._progress_cache

    def feed(self, line: str) -> None:
        line = self._out.scrub(line.rstrip("\r"))
        stripped = line.strip()
        if not stripped:
            return

        if stripped.startswith("{"):
            try:
                parsed: Any = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                message_type = parsed.get("message_type")
                if message_type == "status":
                    self.scan.observe(parsed)
                    self._last_status = parsed
                    self._progress_cache = None
                    return
                if message_type == "summary":
                    self.summary = parsed
                    self._out.add(line, force=True)
                    return

        self._out.add(line)

    def text(self) -> str:
        """Return retained output with the latest progress line appended."""
        return self._out.text(extra=self.progress)


async def pump_stream(
    stream: ByteStream, on_line: Callable[[str], Awaitable[None]]
) -> None:
    """Incrementally UTF-8 decode `stream` and emit complete lines in O(1) memory."""
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    buffer = ""
    while chunk := await stream.read(STREAM_CHUNK_BYTES):
        buffer += decoder.decode(chunk)
        if "\n" in buffer:
            *complete, buffer = buffer.split("\n")
            for line in complete:
                await on_line(line)
        if len(buffer) > MAX_RETAINED_LINE_CHARS:
            await on_line(buffer)
            buffer = ""
    buffer += decoder.decode(b"", final=True)
    if buffer:
        await on_line(buffer)
