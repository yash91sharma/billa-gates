"""Security headers and CSRF checks on HTTP requests.

A pure ASGI middleware so streaming or file responses are not buffered.
Radix UI injects inline <style> tags, so style-src permits 'unsafe-inline'.
"""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.net import format_origin, parse_http_url

CSP = (
    b"default-src 'self'; img-src 'self' data:; "
    b"style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
    b"base-uri 'none'; form-action 'self'; object-src 'none'"
)
SECURITY_HEADERS = [
    (b"content-security-policy", CSP),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"strict-transport-security", b"max-age=31536000"),
]
API_NO_STORE = (b"cache-control", b"no-store, private")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_ALLOWED_FETCH_SITES = frozenset({"same-origin", "none"})


def is_api_path(path: str) -> bool:
    """True when `path` targets the HTTP API."""
    return path == "/api" or path.startswith("/api/")


def _origin_matches_host(origin: str, host: str) -> bool:
    parsed = parse_http_url(origin)
    if parsed is None or parsed.path or parsed.hostname is None:
        return False
    host_parsed = parse_http_url(f"{parsed.scheme}://{host}")
    if host_parsed is None or host_parsed.path:
        return False
    return format_origin(parsed) == format_origin(host_parsed)


def _csrf_error(scope: Scope) -> Response | None:
    """Reject cross-origin, same-site, and non-JSON mutations on API routes."""
    method = str(scope.get("method", "GET")).upper()
    path = str(scope.get("path", ""))
    if method in _SAFE_METHODS or not is_api_path(path):
        return None
    headers = Headers(scope=scope)
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site.lower() not in _ALLOWED_FETCH_SITES:
        return JSONResponse(
            status_code=403,
            content={"detail": "Cross-origin request is not allowed"},
        )
    origin = headers.get("origin")
    if origin is not None and not _origin_matches_host(origin, headers.get("host", "")):
        return JSONResponse(
            status_code=403,
            content={"detail": "Cross-origin request is not allowed"},
        )
    content_type = headers.get("content-type")
    if content_type is not None:
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            return JSONResponse(
                status_code=415,
                content={"detail": "Use Content-Type: application/json"},
            )
    return None


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        is_api = is_api_path(path)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [*message.get("headers", []), *SECURITY_HEADERS]
                if is_api and not any(
                    name.lower() == b"cache-control" for name, _ in headers
                ):
                    headers.append(API_NO_STORE)
                message["headers"] = headers
            await send(message)

        blocked = _csrf_error(scope)
        if blocked is not None:
            await blocked(scope, receive, send_with_headers)
            return

        await self.app(scope, receive, send_with_headers)
