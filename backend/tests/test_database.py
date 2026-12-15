"""Tests for app.db.database — SQLite pragmas and restrictive file permissions."""

import os
import stat

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.db.database import attach_sqlite_pragmas, ensure_db_permissions


def test_ensure_db_permissions_sets_0700_dir_and_0600_file(tmp_path):
    data_dir = tmp_path / "data"
    db_file = data_dir / "billa-gates.db"

    ensure_db_permissions(db_file)

    assert data_dir.is_dir()
    assert db_file.is_file()
    assert stat.S_IMODE(os.stat(data_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(db_file).st_mode) == 0o600


@pytest.mark.asyncio
async def test_sqlite_pragmas_enable_wal_foreign_keys_and_busy_timeout(tmp_path):
    db_file = tmp_path / "test.db"
    eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}", poolclass=NullPool)
    attach_sqlite_pragmas(eng)
    try:
        async with eng.connect() as conn:
            journal = (await conn.execute(text("PRAGMA journal_mode"))).scalar_one()
            fk = (await conn.execute(text("PRAGMA foreign_keys"))).scalar_one()
            busy = (await conn.execute(text("PRAGMA busy_timeout"))).scalar_one()
        assert str(journal).lower() == "wal"
        assert fk == 1
        assert busy == 5000
    finally:
        await eng.dispose()


@pytest.mark.asyncio
async def test_the_test_engine_enforces_foreign_keys_like_production(engine):
    """The shared `engine` fixture must run the app's pragmas.

    Production enables `foreign_keys=ON`; a test engine without it never
    exercises `ON DELETE CASCADE` and passes code that would raise an
    IntegrityError against the real database.
    """
    async with engine.connect() as conn:
        fk = (await conn.execute(text("PRAGMA foreign_keys"))).scalar_one()
    assert fk == 1
