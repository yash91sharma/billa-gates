"""FastAPI dependencies: DB session/factory, auth runtime, cookies, session check."""

from typing import Annotated, AsyncGenerator

from fastapi import Cookie, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth import sessions
from app.auth.state import AuthRuntime
from app.db.database import async_session_maker

READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

BrowserCookie = Annotated[str | None, Cookie(alias=sessions.BROWSER_COOKIE)]


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the async session maker (overridden in tests for in-memory SQLite)."""
    return async_session_maker


SessionFactoryDep = Annotated[
    async_sessionmaker[AsyncSession], Depends(get_session_factory)
]


def get_auth_runtime(request: Request) -> AuthRuntime:
    """Return the app's AuthRuntime, lazily initialized if lifespan did not run."""
    runtime = getattr(request.app.state, "auth", None)
    if runtime is None:
        runtime = AuthRuntime()
        request.app.state.auth = runtime
    return runtime


AuthRuntimeDep = Annotated[AuthRuntime, Depends(get_auth_runtime)]


def bearer_token(header: str | None) -> str | None:
    """Extract a Bearer token from an Authorization header, or return None."""
    if not header:
        return None
    scheme, _, value = header.strip().partition(" ")
    token = value.strip()
    if scheme.lower() != "bearer" or not token or " " in token:
        return None
    return token


def set_browser_cookie(response: Response, token: str) -> None:
    """Set the HttpOnly browser-session cookie (no Max-Age; cleared on browser exit)."""
    response.set_cookie(
        sessions.BROWSER_COOKIE,
        token,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )


def clear_browser_cookie(response: Response) -> None:
    """Delete the HttpOnly browser-session cookie."""
    response.delete_cookie(
        sessions.BROWSER_COOKIE,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )


async def require_session(
    request: Request,
    factory: SessionFactoryDep,
    bg_browser: BrowserCookie = None,
) -> None:
    """Require a valid split-token session. Read-only for GET; writes extend expiry."""
    tab_token = bearer_token(request.headers.get("authorization"))
    if bg_browser is None or tab_token is None:
        raise HTTPException(status_code=401, detail="Log in first")
    if request.method in READ_ONLY_METHODS:
        valid = (
            await sessions.get_valid_session(factory, bg_browser, tab_token) is not None
        )
    else:
        valid = await sessions.touch_session(factory, bg_browser, tab_token) is not None
    if not valid:
        raise HTTPException(status_code=401, detail="Log in first")
