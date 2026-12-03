"""Tests for app.cli — reset-admin and revoke-sessions recovery commands."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.auth import admin as admin_mod
from app.auth import sessions as sessions_mod
from app.cli import main as cli_main
from app.db.models import Admin, AuthSession, BackupJob, ScheduleType


@pytest.mark.asyncio
async def test_reset_admin_and_revoke_sessions_helpers(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)

    # Seed an admin, a session, and a backup job
    async with factory() as s:
        s.add(
            BackupJob(
                id=str(uuid.uuid4()),
                name="Important",
                source_label="docs",
                destination_label="main",
                restic_password="pw",
                schedule_type=ScheduleType.interval,
                schedule_value="6h",
                enabled=True,
            )
        )
        await s.commit()

    created = await admin_mod.create_admin(factory, "hash", "TOTPSECRET", 100)
    assert created is True
    browser_token = sessions_mod.new_browser_token()
    await sessions_mod.create_session(factory, browser_token)

    # revoke-sessions removes sessions but keeps admin + jobs
    await sessions_mod.delete_all_sessions(factory)
    async with factory() as s:
        assert (await s.execute(select(AuthSession))).scalars().all() == []
        assert await s.get(Admin, 1) is not None
        assert len((await s.execute(select(BackupJob))).scalars().all()) == 1

    # Create another session, then reset-admin removes admin + sessions, keeps jobs
    await sessions_mod.create_session(factory, browser_token)
    await admin_mod.reset_admin(factory)
    async with factory() as s:
        assert await s.get(Admin, 1) is None
        assert (await s.execute(select(AuthSession))).scalars().all() == []
        assert len((await s.execute(select(BackupJob))).scalars().all()) == 1


def test_cli_reset_admin_and_revoke_sessions_subcommands(tmp_path, monkeypatch, capsys):
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    import app.cli as cli_mod
    from app.db.models import Base

    db_file = tmp_path / "cli-test.db"
    test_eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}", poolclass=NullPool)
    import asyncio

    async def _init():
        async with test_eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_init())
    test_factory = async_sessionmaker(test_eng, expire_on_commit=False)

    monkeypatch.setattr(
        cli_mod, "_make_session_factory", lambda: (test_eng, test_factory)
    )

    cli_main(["revoke-sessions"])
    assert "revoked" in capsys.readouterr().out.lower()

    # Recreate engine for second subcommand since cli disposes it
    test_eng2 = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}", poolclass=NullPool
    )
    test_factory2 = async_sessionmaker(test_eng2, expire_on_commit=False)
    monkeypatch.setattr(
        cli_mod, "_make_session_factory", lambda: (test_eng2, test_factory2)
    )

    cli_main(["reset-admin"])
    assert "reset" in capsys.readouterr().out.lower()
