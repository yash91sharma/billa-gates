"""Per-tab split-token login sessions (`bg_browser` cookie + RAM Bearer token).

The DB stores only SHA-256 hashes of both tokens. Sessions expire after 5
minutes without user activity, capped at 12 hours from creation.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.db.models import AuthSession

logger = get_logger(__name__)

BROWSER_COOKIE = "bg_browser"
TOKEN_BYTES = 32
MIN_BROWSER_TOKEN_LEN = 32
MAX_BROWSER_TOKEN_LEN = 128
MAX_IDLE = timedelta(minutes=5)
MAX_LIFETIME = timedelta(hours=12)


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_browser_token() -> str:
    """Generate a random token for the HttpOnly browser cookie."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def is_valid_browser_token(token: str | None) -> bool:
    """True when `token` has an acceptable length for the browser cookie."""
    return (
        token is not None
        and MIN_BROWSER_TOKEN_LEN <= len(token) <= MAX_BROWSER_TOKEN_LEN
    )


def _matches(row: AuthSession | None, browser_hash: str, now: datetime) -> bool:
    return (
        row is not None
        and row.expires_at > now
        and hmac.compare_digest(row.browser_hash, browser_hash)
    )


async def create_session(
    factory: async_sessionmaker[AsyncSession],
    browser_token: str,
    *,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Create a per-tab session bound to `browser_token`; return `(tab_token, exp)`."""
    tab_token = secrets.token_urlsafe(TOKEN_BYTES)
    current = now.replace(tzinfo=None) if now is not None else _now_naive()
    expires = current + MAX_IDLE
    async with factory() as session:
        session.add(
            AuthSession(
                token_hash=hash_token(tab_token),
                browser_hash=hash_token(browser_token),
                created_at=current,
                expires_at=expires,
                last_seen_at=current,
            )
        )
        await session.commit()
    return tab_token, expires.replace(tzinfo=timezone.utc)


async def get_valid_session(
    factory: async_sessionmaker[AsyncSession],
    browser_token: str,
    tab_token: str,
    *,
    now: datetime | None = None,
) -> AuthSession | None:
    """Return the session row when valid and bound to `browser_token`. Read-only."""
    current = now.replace(tzinfo=None) if now is not None else _now_naive()
    browser_hash = hash_token(browser_token)
    async with factory() as session:
        row = await session.get(AuthSession, hash_token(tab_token))
        return row if _matches(row, browser_hash, current) else None


async def touch_session(
    factory: async_sessionmaker[AsyncSession],
    browser_token: str,
    tab_token: str,
    *,
    now: datetime | None = None,
) -> datetime | None:
    """Extend a valid session by MAX_IDLE, capped at MAX_LIFETIME."""
    current = now.replace(tzinfo=None) if now is not None else _now_naive()
    browser_hash = hash_token(browser_token)
    async with factory() as session:
        row = await session.get(AuthSession, hash_token(tab_token))
        if row is None or not _matches(row, browser_hash, current):
            return None
        row.last_seen_at = current
        row.expires_at = min(current + MAX_IDLE, row.created_at + MAX_LIFETIME)
        expires = row.expires_at
        await session.commit()
    return expires.replace(tzinfo=timezone.utc)


async def delete_session(
    factory: async_sessionmaker[AsyncSession],
    browser_token: str,
    tab_token: str,
) -> str | None:
    """Delete the session matching `browser_token`; return its token_hash or None."""
    token_hash = hash_token(tab_token)
    browser_hash = hash_token(browser_token)
    async with factory() as session:
        row = await session.get(AuthSession, token_hash)
        if row is None or not hmac.compare_digest(row.browser_hash, browser_hash):
            return None
        await session.delete(row)
        await session.commit()
    return token_hash


async def delete_all_sessions(factory: async_sessionmaker[AsyncSession]) -> None:
    """Delete every active login session."""
    async with factory() as session:
        await session.execute(delete(AuthSession))
        await session.commit()


async def cleanup_expired_sessions(
    factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
) -> int:
    """Remove expired `auth_session` rows from SQLite."""
    current = now.replace(tzinfo=None) if now is not None else _now_naive()
    async with factory() as session:
        result = await session.execute(
            delete(AuthSession).where(AuthSession.expires_at <= current)
        )
        await session.commit()
        return int(result.rowcount or 0)
