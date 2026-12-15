import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def engine():
    from app.db.database import attach_sqlite_pragmas
    from app.db.models import Base

    eng = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # The production pragmas, foreign_keys=ON above all: without it no test
    # exercises ON DELETE CASCADE or sees the IntegrityError production would.
    attach_sqlite_pragmas(eng)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture(autouse=True)
def _patch_backup_runner_engine(engine):
    """Auto-patch DB handles so no test touches /app/data/billa-gates.db."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    with (
        patch("app.services.backup_runner.engine", engine),
        patch("app.main.async_session_maker", factory),
        patch("app.main.ensure_db_permissions"),
    ):
        yield


@pytest.fixture(autouse=True)
def _mock_backup_runner_mount_check():
    """Autouse fixture to mock Billa-Gates mount check to pass by default."""
    with (
        patch("app.services.backup_runner.check_mount_file_exists", return_value=True),
        patch(
            "app.services.backup_runner.check_destination_mount_file_exists",
            return_value=True,
        ),
    ):
        yield


@pytest.fixture(autouse=True)
def _mock_restic_latest_snapshot_id(request):
    """Autouse fixture to mock restic_latest_snapshot_id to return None by default,
    except when running unit tests for restic service itself.
    """
    if "test_restic" in request.module.__name__:
        yield
    else:
        with patch("app.services.restic.restic_latest_snapshot_id", return_value=None):
            yield


@pytest.fixture(autouse=True)
def _mock_ensure_repository(request):
    """Stub repo provisioning so POST /api/jobs never shells out to restic.

    Job creation now initializes the repository (see
    app/services/repository.py::ensure_repository), so without this every
    create test would run a real `restic cat config`/`restic init` against
    /destinations. Tests that assert on provisioning patch it themselves;
    repository's own unit tests opt out.
    """
    if "test_repository" in request.module.__name__:
        yield
        return

    from app.services.repository import RepoOutcome

    with patch(
        "app.services.repository.ensure_repository",
        return_value=(RepoOutcome.initialized, ""),
    ):
        yield


@pytest.fixture(autouse=True)
def _reset_backup_runner_concurrency_state():
    """Reset module-level concurrency state between tests.

    job_locks holds asyncio.Lock objects bound to the test's event loop; an
    instance reused across tests raises 'bound to a different event loop'.
    active_jobs is a plain set but can leak from tests that simulate an
    in-flight run without unwinding the state.
    """
    from app.services import (
        backup_runner,
        destination_usage,
        process_registry,
        snapshot_listing,
    )

    def _clear() -> None:
        backup_runner.job_locks.clear()
        backup_runner.active_jobs.clear()
        process_registry._processes.clear()
        process_registry._canceled.clear()
        snapshot_listing._cache.clear()
        destination_usage._cache.clear()

    _clear()
    yield
    _clear()


@pytest_asyncio.fixture
async def db_session(engine) -> AsyncGenerator[AsyncSession, None]:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(engine) -> AsyncGenerator[AsyncClient, None]:
    from app.api.deps import get_session, get_session_factory, require_session
    from app.main import app

    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with factory() as s:
            yield s

    async def _noop_require_session():
        return None

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[require_session] = _noop_require_session

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def auth_runtime():
    from app.auth.setup_token import SetupToken
    from app.auth.state import AuthRuntime

    return AuthRuntime(setup_token=SetupToken.for_startup(admin_exists=False))


@pytest_asyncio.fixture
async def anon_client(engine, auth_runtime) -> AsyncGenerator[AsyncClient, None]:
    """Unauthenticated HTTPS client that exercises real `require_session`."""
    from app.api.deps import get_auth_runtime, get_session, get_session_factory
    from app.main import app

    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_auth_runtime] = lambda: auth_runtime

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def mock_scheduler():
    m = MagicMock()
    m.running = True
    m.add_job = MagicMock()
    m.remove_job = MagicMock()
    m.get_job = MagicMock(return_value=None)
    m.get_jobs = MagicMock(return_value=[])
    return m


# ── helpers ──────────────────────────────────────────────────────────────────


class FakeStream:
    """Minimal StreamReader stand-in that hands out a payload in chunks.

    `restic_backup` consumes stdout/stderr incrementally (see
    app/services/restic_stream.py::pump_stream), so the fake has to *drain* — an
    always-returns-everything read() would spin forever. `chunk_size` lets a
    test force reads to land mid-line (or mid-UTF-8-character).
    """

    def __init__(self, data: bytes, chunk_size: int = 65536) -> None:
        self._data = data
        self._pos = 0
        self._chunk_size = chunk_size

    async def read(self, n: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        size = self._chunk_size if n is None or n < 0 else min(n, self._chunk_size)
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


def make_fake_process(
    returncode: int, stdout: str = "", stderr: str = "", chunk_size: int = 65536
) -> "AsyncMock":
    """A stand-in for the process `asyncio.create_subprocess_exec` returns.

    Serves both consumption styles: `communicate()` for the capturing commands
    and drainable `stdout`/`stderr` streams for `restic backup`.
    """
    proc = AsyncMock()
    proc.returncode = returncode
    proc.stdout = FakeStream(stdout.encode(), chunk_size)
    proc.stderr = FakeStream(stderr.encode(), chunk_size)
    proc.communicate = AsyncMock(return_value=(stdout.encode(), stderr.encode()))
    proc.wait = AsyncMock(return_value=returncode)
    proc.kill = MagicMock()
    proc.terminate = MagicMock()
    return proc


def make_job_payload(**overrides) -> dict:
    base = {
        "name": "Test Backup",
        "source_label": "documents",
        "destination_label": "main",
        "restic_password": "secret123",
        "schedule_type": "interval",
        "schedule_value": "6h",
        "enabled": True,
    }
    base.update(overrides)
    return base


def make_run_row(db_session, job_id: str, **overrides):
    """Insert a BackupRun row directly into the test DB."""
    from app.db.models import BackupRun, RunStatus, TriggeredBy

    now = datetime.now(timezone.utc)
    run = BackupRun(
        id=str(uuid.uuid4()),
        job_id=job_id,
        status=overrides.pop("status", RunStatus.success),
        triggered_by=overrides.pop("triggered_by", TriggeredBy.manual),
        started_at=overrides.pop("started_at", now),
        finished_at=overrides.pop("finished_at", now),
        **overrides,
    )
    db_session.add(run)
    return run
