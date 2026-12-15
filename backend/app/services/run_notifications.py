"""What the app's settings mean to a run, and the Web Push alerts a run sends.

A pipeline reads ``AppSettings`` exactly once, at the top, into the frozen
:class:`RunSettings` snapshot below, and everything downstream — the timeouts,
the auto-unlock decision, and every Web Push notification — comes from that one
read. The snapshot is frozen because a backup can run for hours: a step that
rewrote it would make the completion push disagree with the start push.

Two rules hold for every push:

* **event-gated.** Each event has its own switch on the settings page. When no
  browser/PWA device is subscribed, ``send_all`` is a cheap no-op.
* **a push can never fail a run.** Notifications are a side-effect. An
  exception escaping one would leave the run row at ``status=running``, and the
  overlap check would skip every future trigger of that job. Every send is
  wrapped.
"""

from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger, log_call
from app.db.models import AppSettings
from app.services.push import Priority, PushMessage, send_all
from app.services.run_records import SessionFactory

logger = get_logger(__name__)

# How much of an error lands in a push body; the run page holds the full text.
_ERROR_EXCERPT_CHARS: int = 200
_UNKNOWN_ERROR: str = "Unknown error"


async def _try_notify(message: PushMessage, factory: SessionFactory) -> None:
    """Send a Web Push notification, absorbing any failure."""
    try:
        await send_all(message, factory)
    except Exception as exc:
        logger.warning("send_all failed (non-fatal): %r", exc)


def _row_default(column: str) -> Any:
    """The value a freshly created ``AppSettings`` row holds for ``column``.

    ``RunSettings`` takes its defaults from here rather than declaring its own:
    a second copy had already drifted (every alert off here, every alert on in
    a new row), so "does a failed run push?" depended on whether a run found
    the row.
    """
    return field(default=AppSettings.__table__.c[column].default.arg)


@dataclass(frozen=True)
class RunSettings:
    """The settings snapshot a pipeline takes at startup."""

    notify_on_start: bool = _row_default("notify_on_start")
    notify_on_success: bool = _row_default("notify_on_success")
    notify_on_failure: bool = _row_default("notify_on_failure")
    notify_on_warning: bool = _row_default("notify_on_warning")
    notify_on_verification: bool = _row_default("notify_on_verification")
    default_job_timeout_hours: int = _row_default("default_job_timeout_hours")
    auto_unlock: bool = _row_default("auto_unlock")
    metadata_timeout_seconds: int = _row_default("metadata_timeout_seconds")

    @classmethod
    @log_call
    async def load(cls, factory: SessionFactory) -> "RunSettings":
        """Read the singleton settings row, or return the shipped defaults."""
        async with factory() as s:
            row: AppSettings | None = await s.get(AppSettings, 1)
            if row is None:
                logger.info("no AppSettings row; running with defaults")
                return cls()
            return cls(
                notify_on_start=row.notify_on_start,
                notify_on_success=row.notify_on_success,
                notify_on_failure=row.notify_on_failure,
                notify_on_warning=row.notify_on_warning,
                notify_on_verification=row.notify_on_verification,
                default_job_timeout_hours=row.default_job_timeout_hours,
                auto_unlock=row.auto_unlock,
                metadata_timeout_seconds=row.metadata_timeout_seconds,
            )

    def notifier(
        self,
        job_name: str,
        *,
        factory: SessionFactory | None = None,
        run_path: str = "/",
    ) -> "RunNotifier":
        """The push helper for one job's run."""
        return RunNotifier(self, job_name, factory=factory, run_path=run_path)


class RunNotifier:
    """The pushes one run may send, each gated on its own setting."""

    def __init__(
        self,
        settings: RunSettings,
        job_name: str,
        *,
        factory: SessionFactory | None = None,
        run_path: str = "/",
    ) -> None:
        self._settings = settings
        self._job_name = job_name
        self._factory = factory
        self._run_path = run_path

    async def _push(
        self,
        enabled: bool,
        title: str,
        body: str,
        *,
        priority: Priority = "default",
    ) -> None:
        if not enabled or self._factory is None:
            return
        await _try_notify(
            PushMessage(
                title=title,
                body=body,
                path=self._run_path,
                priority=priority,
            ),
            self._factory,
        )

    async def backup_started(self, source_label: str, destination_label: str) -> None:
        await self._push(
            self._settings.notify_on_start,
            f"Starting backup: {self._job_name}",
            f"Source: {source_label}, Destination: {destination_label}",
            priority="default",
        )

    async def backup_succeeded(
        self, duration_seconds: int | None, files_changed: int | None
    ) -> None:
        await self._push(
            self._settings.notify_on_success,
            f"Backup succeeded: {self._job_name}",
            f"Duration: {duration_seconds}s, Files: {files_changed}",
            priority="default",
        )

    async def backup_warned(
        self, duration_seconds: int | None, reasons: list[str]
    ) -> None:
        await self._push(
            self._settings.notify_on_warning,
            f"Backup completed with warnings: {self._job_name}",
            f"Duration: {duration_seconds}s — {'; '.join(reasons)}.",
            priority="high",
        )

    async def failed(
        self,
        message: str | None,
        *,
        kind_label: str = "Backup",
        fallback: str = _UNKNOWN_ERROR,
    ) -> None:
        await self._push(
            self._settings.notify_on_failure,
            f"{kind_label} failed: {self._job_name}",
            (message or "")[:_ERROR_EXCERPT_CHARS] if message else fallback,
            priority="high",
        )

    async def canceled(self, duration_seconds: int | None, *, kind_label: str) -> None:
        await self._push(
            self._settings.notify_on_warning,
            f"{kind_label} canceled: {self._job_name}",
            f"Duration: {duration_seconds}s — canceled by user.",
            priority="high",
        )

    async def verification_started(self, check_mode: str) -> None:
        await self._push(
            self._settings.notify_on_verification,
            f"Verification started: {self._job_name}",
            f"Running integrity check (mode: {check_mode})...",
            priority="default",
        )

    async def verification_finished(self, *, passed: bool) -> None:
        status: str = "passed" if passed else "failed"
        await self._push(
            self._settings.notify_on_verification,
            f"Verification {status}: {self._job_name}",
            f"Check status: {status}",
            priority="default" if passed else "high",
        )
