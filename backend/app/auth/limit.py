"""In-memory login rate limiter and sliding-window call cap."""

import math
import threading
from collections import deque
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime, timedelta

from app.core.time import utcnow_aware

MAX_FAILURES = 5
BLOCK_TIME = timedelta(minutes=15)
PASSKEY_BEGIN_MAX_CALLS = 15
PASSKEY_BEGIN_WINDOW = timedelta(minutes=1)


class LoginLimit:
    """Block setup/login for 15 minutes after 5 failed attempts; serialize checks."""

    def __init__(self, now_fn: Callable[[], datetime] = utcnow_aware) -> None:
        self._now = now_fn
        self._lock = threading.Lock()
        self._attempt_lock = threading.Lock()
        self._failures = 0
        self._blocked_until: datetime | None = None

    @contextmanager
    def attempt(self) -> Generator[bool]:
        """Allow one auth check at a time so concurrent Argon2id calls cannot OOM."""
        acquired = self._attempt_lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                self._attempt_lock.release()

    def retry_after(self) -> int | None:
        """Seconds until block expires (rounded up), or None if unblocked."""
        with self._lock:
            if self._blocked_until is None:
                return None
            left = (self._blocked_until - self._now()).total_seconds()
            if left <= 0:
                self._failures = 0
                self._blocked_until = None
                return None
            return math.ceil(left)

    def failure(self) -> None:
        """Record a failed attempt; the fifth starts the 15-minute block."""
        with self._lock:
            now = self._now()
            if self._blocked_until is not None and now >= self._blocked_until:
                self._failures = 0
                self._blocked_until = None
            self._failures += 1
            if self._failures >= MAX_FAILURES:
                self._blocked_until = now + BLOCK_TIME

    def success(self) -> None:
        """Reset failure count and clear any active block."""
        with self._lock:
            self._failures = 0
            self._blocked_until = None


class WindowLimit:
    """Sliding-window call cap (at most `max_calls` inside `window`)."""

    def __init__(
        self,
        max_calls: int = PASSKEY_BEGIN_MAX_CALLS,
        window: timedelta = PASSKEY_BEGIN_WINDOW,
        now_fn: Callable[[], datetime] = utcnow_aware,
    ) -> None:
        self._now = now_fn
        self._lock = threading.Lock()
        self._max_calls = max_calls
        self._window = window
        self._calls: deque[datetime] = deque()

    def take(self) -> int | None:
        """Record one call and return None, or return Retry-After seconds if capped."""
        now = self._now()
        cutoff = now - self._window
        with self._lock:
            while self._calls and self._calls[0] <= cutoff:
                self._calls.popleft()
            if len(self._calls) >= self._max_calls:
                left = (self._calls[0] + self._window - now).total_seconds()
                return max(1, math.ceil(left))
            self._calls.append(now)
            return None
