"""The sole `create_subprocess_exec` site in `app/` (pinned by AST test).

Every restic subprocess gets: process-registry tracking (for cancel), bounded
timeout, SIGTERM-before-SIGKILL termination, and contained launch failures.
"""

import asyncio
import contextlib
import os
import uuid
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from app.core.logging import get_logger, log_call
from app.services import process_registry
from app.services.process_registry import terminate_process

logger = get_logger(__name__)


@contextlib.contextmanager
def _tracked(
    run_id: uuid.UUID | None, proc: asyncio.subprocess.Process
) -> Iterator[None]:
    if run_id is None:
        yield
        return
    process_registry.register(run_id, proc)
    try:
        yield
    finally:
        process_registry.unregister(run_id)


@dataclass(frozen=True)
class ResticOutcome:
    """Completed (`error is None`), timed out (`timed_out=True`), or failed launch."""

    returncode: int = -1
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False
    error: BaseException | None = None


OutputConsumer = Callable[[asyncio.subprocess.Process], Awaitable[None]]


@log_call
async def run_restic(
    argv: Sequence[str],
    *,
    env_overrides: Mapping[str, str] | None = None,
    timeout_seconds: float,
    run_id: uuid.UUID | None = None,
    consume: OutputConsumer | None = None,
) -> ResticOutcome:
    """Run one restic subprocess to completion, timeout, or contained launch failure."""
    env: Mapping[str, str] | None = (
        None if env_overrides is None else {**os.environ, **env_overrides}
    )
    captured: tuple[bytes, bytes] = (b"", b"")

    async def _capture(proc: asyncio.subprocess.Process) -> None:
        nonlocal captured
        captured = await proc.communicate()

    consumer: OutputConsumer = _capture if consume is None else consume

    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        with _tracked(run_id, proc):
            try:
                await asyncio.wait_for(consumer(proc), timeout=timeout_seconds)
            except asyncio.TimeoutError as exc:
                await terminate_process(proc)
                logger.warning(
                    "restic %s timed out after %ss",
                    argv[1] if len(argv) > 1 else argv[0],
                    timeout_seconds,
                )
                return ResticOutcome(timed_out=True, error=exc)
            except BaseException:
                if proc.returncode is None:
                    await terminate_process(proc)
                raise
    except Exception as exc:
        logger.error("restic command failed to run argv=%s error=%r", list(argv), exc)
        return ResticOutcome(error=exc)

    if proc.returncode is None:
        raise RuntimeError("restic subprocess exited without a return code")
    return ResticOutcome(proc.returncode, captured[0], captured[1])
