"""FastAPI application factory.

Route registration order matters:
  1. API routers (all /api/* routes).
  2. Static file mount for the built React bundle.
  3. Catch-all SPA route — must be LAST so it does not shadow API routes.
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.deps import require_session
from app.api.headers import SecurityHeadersMiddleware
from app.api.routes import auth, jobs, mounts, passkeys, push, runs
from app.api.routes import settings as settings_router
from app.auth.admin import has_admin
from app.auth.setup_token import SetupToken
from app.auth.state import AuthRuntime
from app.core import config as config_module
from app.core.crypto import reseal_secrets
from app.core.logging import RequestLoggingMiddleware, get_logger, setup_logging
from app.core.scheduler import shutdown_scheduler, start_scheduler
from app.db.database import async_session_maker, ensure_db_permissions


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Run startup tasks (logging, DB hardening, secret re-seal, auth, scheduler)."""
    setup_logging()
    logger = get_logger(__name__)
    try:
        ensure_db_permissions()
    except OSError as exc:
        logger.warning("could not enforce DB permissions: %s", exc)
    await reseal_secrets(async_session_maker, config_module.settings.bg_secret_key)
    admin_exists = await has_admin(async_session_maker)
    app.state.auth = AuthRuntime(
        setup_token=SetupToken.for_startup(admin_exists=admin_exists)
    )
    logger.info("billa-gates startup: initialising scheduler")
    await start_scheduler()
    logger.info("billa-gates ready")
    yield
    logger.info("billa-gates shutdown: stopping scheduler")
    await shutdown_scheduler()
    logger.info("billa-gates stopped")


app = FastAPI(
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Flatten Pydantic v2 validation errors into a single human-readable string.

    FastAPI's default 422 response has detail as a list; tests expect a string
    so they can do substring checks like 'assert "field" in detail.lower()'.
    """
    errors = exc.errors()
    parts: list[str] = []
    for e in errors:
        # loc is a tuple like ('body', 'field_name') or ('body',) for model errors.
        loc = ".".join(str(s) for s in e["loc"] if s != "body")
        msg = e["msg"]
        parts.append(f"{loc}: {msg}" if loc else msg)
    detail = "; ".join(parts)
    return JSONResponse(status_code=422, content={"detail": detail})


app.add_middleware(RequestLoggingMiddleware)
# Outermost middleware: stamps security headers + API no-store and enforces
# CSRF checks before any route handler or logging wrapper runs.
app.add_middleware(SecurityHeadersMiddleware)

# ── API routers ───────────────────────────────────────────────────────────────

_protected = [Depends(require_session)]
app.include_router(settings_router.health_router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(jobs.router, prefix="/api", dependencies=_protected)
app.include_router(runs.router, prefix="/api", dependencies=_protected)
app.include_router(mounts.router, prefix="/api", dependencies=_protected)
app.include_router(settings_router.router, prefix="/api", dependencies=_protected)
app.include_router(passkeys.router, prefix="/api", dependencies=_protected)
app.include_router(push.router, prefix="/api", dependencies=_protected)

# ── Static files (built React bundle) ────────────────────────────────────────

_STATIC_DIR = Path("/app/static")
if _STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# ── Service worker (root scope) ──────────────────────────────────────────────


@app.get("/sw.js", include_in_schema=False)
async def service_worker() -> Response:
    """Serve the PWA service worker from the site root.

    The bundle emits `sw.js` under the `/static/` prefix, but a service worker
    only controls pages within (or below) the path it is served from. The SPA
    lives at the root (`/`, `/jobs`, …), so the worker must be served from `/`
    to obtain root scope. `Service-Worker-Allowed: /` is sent defensively so
    the browser accepts the root scope regardless of the request path.

    Registered before the catch-all so it is not shadowed by the SPA route.
    """
    sw = _STATIC_DIR / "sw.js"
    if sw.exists():
        return FileResponse(
            str(sw),
            media_type="application/javascript",
            headers={
                "Service-Worker-Allowed": "/",
                "Cache-Control": "no-cache",
            },
        )
    return Response(status_code=404)


# ── Catch-all SPA route (must be registered last) ────────────────────────────


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_catch_all(full_path: str) -> Response:
    """Serve index.html for any path not matched by an API route.

    Enables client-side routing in the React SPA. Unknown /api/* paths return
    a JSON 404 rather than falling through to index.html.
    """
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    index = _STATIC_DIR / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return Response(status_code=404)
