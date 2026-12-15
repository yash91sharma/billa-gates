"""Central logging infrastructure.

All modules must obtain loggers via get_logger() and annotate non-trivial
functions with @log_call.  Sensitive fields are redacted automatically.

Every HTTP request is assigned a 12-character request ID by
``RequestLoggingMiddleware`` and propagated via ``contextvars`` so every log
line emitted while handling that request carries the same ID.  This makes
end-to-end debugging possible with ``grep "<request_id>" app.log``.
"""

import contextvars
import dataclasses
import functools
import inspect
import logging
import os
import time
import uuid
from collections.abc import Callable
from typing import TypeVar, cast, overload

from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

F = TypeVar("F", bound=Callable[..., object])

# Names whose values are replaced with "***" wherever they appear in logged
# data: dict keys, Pydantic model fields, dataclass fields, keyword-argument
# names, and positional-parameter names (the restic wrappers take the repo
# password as a positional `password` argument; send_notification takes the
# ntfy token as `token`).
#
# RESTIC_PASSWORD is the same secret one layer down: the password reaches
# restic as an environment variable, so the dict that carries it
# (restic.build_restic_env_overrides) is logged both as a return value and as
# an argument to restic_process.run_restic. Matching only `password` left the
# key that decrypts every backup in the repository sitting in the DEBUG log.
SENSITIVE_FIELDS: set[str] = {
    "restic_password",
    "ntfy_token",
    "password",
    "token",
    "RESTIC_PASSWORD",
    "totp_secret",
    "otpauth_uri",
    "qr_svg",
    "secret_key",
    "bg_secret_key",
    "tab_token",
    "browser_token",
    # The same browser token under the cookie's own name: FastAPI passes it to
    # the auth handlers as the `bg_browser` kwarg, which @log_call logs.
    "bg_browser",
    "session_token",
    "private_key",
    "private_key_pem",
    "p256dh",
    "auth",
    "authorization",
    "cookie",
    "set-cookie",
    "x-bg-tab-token",
    "setup_token",
    "totp_code",
    "credential",
    "secret",
    "raw_key",
}
_SENSITIVE_FIELDS_LOWER: frozenset[str] = frozenset(k.lower() for k in SENSITIVE_FIELDS)


def _is_sensitive_key(key: object) -> bool:
    return isinstance(key, str) and key.lower() in _SENSITIVE_FIELDS_LOWER


# Maximum repr length for logged return values; protects logs from being
# flooded by large restic stdout blobs and similar.
_MAX_RETURN_REPR_LEN: int = 500


def _truncate_repr(value: object) -> str:
    s = repr(value)
    if len(s) > _MAX_RETURN_REPR_LEN:
        return s[:_MAX_RETURN_REPR_LEN] + "...<truncated>"
    return s


# Per-request ID populated by RequestLoggingMiddleware; readable anywhere in
# the async call stack via get_request_id().
_request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)


def get_request_id() -> str | None:
    """Return the current request's ID, or None if called outside a request."""
    return _request_id_var.get()


class RequestIdFilter(logging.Filter):
    """Inject the current request_id (or ``"none"``) onto every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id() or "none"
        return True


@overload
def sanitize(data: dict[str, object]) -> dict[str, object]: ...


@overload
def sanitize(data: list[object]) -> list[object]: ...


@overload
def sanitize(data: tuple[object, ...]) -> tuple[object, ...]: ...


@overload
def sanitize(data: object) -> object: ...


def sanitize(data: object) -> object:
    """Recursively redact sensitive keys from dicts, Pydantic models, and
    dataclasses; leave other types unchanged."""
    if isinstance(data, BaseModel):
        # A model's repr prints every field (restic_password included), so it
        # must never reach a log line as-is. Dump to a dict and recurse —
        # the dict branch below applies the key redaction.
        return sanitize(data.model_dump())
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        # Dataclasses like VapidKeys print every field in repr() as well;
        # extract fields directly rather than using asdict() so non-copyable
        # attributes still redact safely.
        return sanitize(
            {f.name: getattr(data, f.name) for f in dataclasses.fields(data)}
        )
    if isinstance(data, dict):
        dict_data = cast(dict[str, object], data)
        return {
            k: "***" if _is_sensitive_key(k) else sanitize(v)
            for k, v in dict_data.items()
        }
    if isinstance(data, list):
        list_data = cast(list[object], data)
        return [sanitize(item) for item in list_data]
    if isinstance(data, tuple):
        tuple_data = cast(tuple[object, ...], data)
        return tuple(sanitize(item) for item in tuple_data)
    return data


def get_logger(name: str) -> logging.Logger:
    """Return a named logger for the given module."""
    return logging.getLogger(name)


def _sensitive_positions(fn: Callable[..., object]) -> set[int]:
    """Positional indices of parameters whose *names* are sensitive.

    ``sanitize`` redacts by dict key, which covers kwargs — but the restic
    wrappers receive the repo password positionally, where no key exists to
    match on. Resolved once at decoration time from the function signature.
    Returns an empty set when the signature cannot be inspected (builtins,
    C extensions) so redaction degrades gracefully instead of breaking the
    decorator.
    """
    try:
        params = list(inspect.signature(fn).parameters.values())
    except TypeError, ValueError:
        return set()
    return {
        i
        for i, p in enumerate(params)
        if p.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        and _is_sensitive_key(p.name)
    }


def _redact_positional(
    args: tuple[object, ...], sensitive_positions: set[int]
) -> tuple[object, ...]:
    """Replace sensitive positional argument values with "***"."""
    if not sensitive_positions:
        return args
    return tuple(
        "***" if i in sensitive_positions else value for i, value in enumerate(args)
    )


def log_call(fn: F) -> F:
    """Decorator that logs entry, exit, and exceptions for any function.

    Works for both sync and async functions.  Sanitizes all logged args/kwargs
    so that sensitive field values are never written to logs — by dict key /
    model field / kwarg name, and by positional-parameter name (e.g. the
    ``password`` argument of every restic wrapper).
    """
    logger: logging.Logger = get_logger(fn.__module__)
    sensitive_positions: set[int] = _sensitive_positions(fn)

    if not inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        def sync_wrapper(*args: object, **kwargs: object) -> object:
            # Both sanitize() and _truncate_repr() build throwaway copies of
            # the data, so they must not run when the DEBUG line they feed
            # would be discarded anyway. _truncate_repr in particular repr()s
            # the whole return value before trimming it: on restic_backup,
            # whose return carried the full stdout blob, that one call roughly
            # doubled peak memory (measured 549 MB → 951 MB on a 210 MB stream)
            # at the default INFO level.
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(
                    "%s called args=%s kwargs=%s",
                    fn.__name__,
                    sanitize(_redact_positional(args, sensitive_positions)),
                    sanitize(kwargs),
                )
            try:
                result: object = fn(*args, **kwargs)
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug(
                        "%s returned %s", fn.__name__, _truncate_repr(sanitize(result))
                    )
                return result
            except Exception as exc:
                logger.exception("%s raised %s", fn.__name__, exc)
                raise

        return cast(F, sync_wrapper)

    @functools.wraps(fn)
    async def async_wrapper(*args: object, **kwargs: object) -> object:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "%s called args=%s kwargs=%s",
                fn.__name__,
                sanitize(_redact_positional(args, sensitive_positions)),
                sanitize(kwargs),
            )
        try:
            result: object = await fn(*args, **kwargs)
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(
                    "%s returned %s", fn.__name__, _truncate_repr(sanitize(result))
                )
            return result
        except Exception as exc:
            logger.exception("%s raised %s", fn.__name__, exc)
            raise

    return cast(F, async_wrapper)


LOG_FORMAT: str = (
    "%(asctime)s [%(request_id)s] %(levelname)s %(name)s:%(funcName)s - %(message)s"
)

_OUR_HANDLER_FLAG: str = "_billa_gates_log_handler"
_factory_installed: bool = False


def _install_request_id_factory() -> None:
    """Install a LogRecordFactory that stamps every record with request_id.

    Using a factory (in addition to RequestIdFilter) means the attribute is
    present on every LogRecord at creation time, so handlers added later
    (e.g. pytest's caplog handler) see it without extra wiring.  Idempotent.
    """
    global _factory_installed
    if _factory_installed:
        return
    base_factory = logging.getLogRecordFactory()

    def factory(*args: object, **kwargs: object) -> logging.LogRecord:
        record = base_factory(*args, **kwargs)
        record.request_id = get_request_id() or "none"
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


def setup_logging() -> None:
    """Configure root logger from LOG_LEVEL env var (default INFO).

    Called once from the FastAPI lifespan handler.  Configures the format to
    include the per-request ID and ensures every LogRecord carries the
    ``request_id`` attribute via both a record factory and a filter.

    Idempotent and non-destructive: never removes external handlers (e.g.
    pytest's caplog handler) and never adds duplicate stream handlers.
    """
    raw_level: str = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    level_value: int | None = logging.getLevelNamesMapping().get(raw_level)
    root_logger = logging.getLogger()
    if level_value is None:
        root_logger.setLevel(logging.INFO)
    else:
        root_logger.setLevel(level_value)

    has_our_handler: bool = any(
        getattr(h, _OUR_HANDLER_FLAG, False) for h in root_logger.handlers
    )
    if not has_our_handler:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        handler.addFilter(RequestIdFilter())
        setattr(handler, _OUR_HANDLER_FLAG, True)
        root_logger.addHandler(handler)

    _install_request_id_factory()

    if level_value is None:
        get_logger(__name__).warning(
            "invalid LOG_LEVEL=%r; falling back to INFO", raw_level
        )

    # Suppress third-party loggers below WARNING where their DEBUG output
    # carries secrets past every key-based redaction: httpx/httpcore print
    # outbound push URLs and Authorization headers, and aiosqlite prints every
    # SQL statement with its parameters — including the INSERT that stores a
    # job's restic password (plaintext when BG_SECRET_KEY is not set).
    quiet_level = max(logging.WARNING, root_logger.level)
    for name in ("httpx", "httpcore", "aiosqlite"):
        logging.getLogger(name).setLevel(quiet_level)


class RequestLoggingMiddleware:
    """Pure ASGI middleware that logs every HTTP request with method, path,
    response status, and duration.

    Generates a 12-character hex request ID per request, stores it in the
    ``_request_id_var`` ContextVar so every log line emitted while handling
    the request carries the same ID, and clears the ContextVar on exit.

    Emits two log lines per request (per design doc §16):
    - entry: ``→ METHOD /path``
    - exit:  ``← METHOD /path status=<code> duration_ms=<ms>``

    Request bodies are not logged here; the ``@log_call`` decorator on each
    route handler already logs the sanitized Pydantic body parameter.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id: str = uuid.uuid4().hex[:12]
        token = _request_id_var.set(request_id)
        logger: logging.Logger = get_logger(__name__)
        method: str = str(scope.get("method", ""))
        path: str = str(scope.get("path", ""))
        start: float = time.perf_counter()
        status_code: int | None = None

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        logger.info("→ %s %s", method, path)
        try:
            await self.app(scope, receive, send_wrapper)
            if status_code is not None:
                duration_ms: int = int((time.perf_counter() - start) * 1000)
                logger.info(
                    "← %s %s status=%d duration_ms=%d",
                    method,
                    path,
                    status_code,
                    duration_ms,
                )
        finally:
            _request_id_var.reset(token)
