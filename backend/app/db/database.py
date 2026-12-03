"""Async SQLite database engine, pragmas, and restrictive file permissions."""

from pathlib import Path
from typing import Any, AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

DB_PATH = Path("/app/data/billa-gates.db")
DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"
BUSY_TIMEOUT_MS = 5000


def ensure_db_permissions(db_path: Path = DB_PATH) -> None:
    """Create the DB parent directory (0700) and DB file (0600) if missing.

    SQLite propagates the DB file's permissions to its `-wal` and `-shm` files.
    """
    parent = db_path.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent.chmod(0o700)
    db_path.touch(mode=0o600, exist_ok=True)
    db_path.chmod(0o600)


def _set_pragmas(dbapi_connection: Any, _record: Any) -> None:
    """Configure SQLite pragmas on each new connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    finally:
        cursor.close()


def attach_sqlite_pragmas(eng: AsyncEngine) -> None:
    """Register the SQLite pragma listener on `eng`."""
    event.listen(eng.sync_engine, "connect", _set_pragmas)


engine = create_async_engine(DATABASE_URL, echo=False, poolclass=NullPool)
attach_sqlite_pragmas(engine)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session
