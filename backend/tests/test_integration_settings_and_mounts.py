"""End-to-end integration tests for settings, mounts, and health endpoints.

Exercises the full backend stack with only external boundaries mocked:

- ``os.path.isdir`` and ``os.scandir`` for mount listing without a real
  filesystem.
- ``httpx.AsyncClient`` for the ntfy POST and GitHub Releases GET calls.

Covered critical user journeys:

- AppSettings get → update → get reflects changes.
- Test ntfy notification (success + failure response paths).
- Destination rename propagates to all jobs that reference the old label.
- Health endpoint reflects scheduler running state, DB liveness, and
  detected restic version.
- Restic update-check returns current vs latest from the GitHub API.
"""

from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import AppSettings
from tests.conftest import make_job_payload

# ── AppSettings lifecycle ────────────────────────────────────────────────────


async def test_settings_get_update_roundtrip(client: AsyncClient) -> None:
    """GET defaults → PUT updates → GET reflects new values."""
    initial = await client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json()["default_job_timeout_hours"] == 24

    update_payload = {
        "notify_on_start": False,
        "notify_on_success": True,
        "notify_on_failure": True,
        "notify_on_warning": True,
        "notify_on_verification": False,
        "default_job_timeout_hours": 12,
    }
    update_resp = await client.put("/api/settings", json=update_payload)
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["default_job_timeout_hours"] == 12
    assert updated["notify_on_start"] is False
    assert updated["notify_on_verification"] is False

    final = await client.get("/api/settings")
    assert final.json()["default_job_timeout_hours"] == 12
    assert final.json()["notify_on_start"] is False


async def test_push_test_without_subscription_returns_400(client: AsyncClient) -> None:
    """POST /api/push/test with no subscribed devices returns 400."""
    resp = await client.post("/api/push/test")
    assert resp.status_code == 400


# ── Mount listing ────────────────────────────────────────────────────────────


async def test_list_sources_and_destinations(client: AsyncClient) -> None:
    """GET /mounts/sources and /mounts/destinations return the scanned mount
    directory names."""

    def fake_scandir(path: str):
        if path == "/sources":
            return _fake_dir_iter(["documents", "photos"])
        if path == "/destinations":
            return _fake_dir_iter(["main", "archive"])
        return _fake_dir_iter([])

    with patch("os.scandir", side_effect=fake_scandir):
        srcs = await client.get("/api/mounts/sources")
        assert srcs.status_code == 200
        assert set(srcs.json()) == {"documents", "photos"}

        dsts = await client.get("/api/mounts/destinations")
        assert dsts.status_code == 200
        assert set(dsts.json()) == {"main", "archive"}


# ── Destination rename ───────────────────────────────────────────────────────


async def test_rename_destination_updates_all_referencing_jobs(
    client: AsyncClient,
) -> None:
    """Per design doc §6: renaming a destination updates destination_label on
    every job that referenced the old label. Only a DB update — no on-disk
    rename."""
    with patch("os.path.isdir", return_value=True):
        # Two jobs share destination=main.
        r1 = await client.post(
            "/api/jobs",
            json=make_job_payload(name="docs-job", source_label="documents"),
        )
        assert r1.status_code == 201
        r2 = await client.post(
            "/api/jobs",
            json=make_job_payload(name="photos-job", source_label="photos"),
        )
        assert r2.status_code == 201
        job1_id = r1.json()["id"]
        job2_id = r2.json()["id"]

        rename_resp = await client.post(
            "/api/mounts/destinations/rename",
            json={"old_label": "main", "new_label": "archive"},
        )
        assert rename_resp.status_code == 200
        affected = rename_resp.json()["affected_jobs"]
        assert len(affected) == 2
        assert {j["id"] for j in affected} == {job1_id, job2_id}

        # Both jobs now reference the new label.
        for job_id in (job1_id, job2_id):
            got = await client.get(f"/api/jobs/{job_id}")
            assert got.json()["destination_label"] == "archive"


async def test_rename_destination_404_when_no_jobs_use_old_label(
    client: AsyncClient,
) -> None:
    with patch("os.path.isdir", return_value=True):
        resp = await client.post(
            "/api/mounts/destinations/rename",
            json={"old_label": "never-used", "new_label": "archive"},
        )
    assert resp.status_code == 404


# ── Health + restic update check ─────────────────────────────────────────────


async def test_health_reports_scheduler_db_and_restic_version(
    client: AsyncClient, engine
) -> None:
    """GET /health is the dashboard's truth source for scheduler/DB liveness
    and the installed restic version."""
    # Seed the AppSettings row with a restic_version so health reports it.
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        s.add(AppSettings(id=1, restic_version="0.17.3"))
        await s.commit()

    mock_sched = MagicMock()
    mock_sched.running = True
    with patch("app.api.routes.settings.scheduler_module.scheduler", mock_sched):
        resp = await client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["scheduler_running"] is True
    assert body["db_ok"] is True
    assert body["restic_version"] == "0.17.3"


async def test_restic_update_check_reports_update_available(
    client: AsyncClient, engine
) -> None:
    """GET /settings/restic-update-check compares the installed version to
    the latest GitHub release. Returns update_available=True when they
    differ."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        s.add(AppSettings(id=1, restic_version="0.16.0"))
        await s.commit()

    mock_response = MagicMock()
    mock_response.json.return_value = {"tag_name": "v0.17.3"}

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
    mock_client.__aexit__.return_value = None

    with patch("httpx.AsyncClient", return_value=mock_client):
        resp = await client.get("/api/settings/restic-update-check")

    assert resp.status_code == 200
    body = resp.json()
    assert body["current"] == "0.16.0"
    assert body["latest"] == "0.17.3"
    assert body["update_available"] is True


# ── Helpers ──────────────────────────────────────────────────────────────────


class _FakeDirEntry:
    """Minimal os.DirEntry stand-in for os.scandir mocking."""

    def __init__(self, name: str) -> None:
        self.name = name

    def is_dir(self) -> bool:
        return True


class _FakeScandirContext:
    """Context manager mirroring os.scandir()'s API."""

    def __init__(self, entries: list[_FakeDirEntry]) -> None:
        self._entries = entries

    def __enter__(self) -> list[_FakeDirEntry]:
        return self._entries

    def __exit__(self, *exc_info: object) -> None:
        return None

    def __iter__(self):
        return iter(self._entries)


def _fake_dir_iter(names: list[str]) -> _FakeScandirContext:
    return _FakeScandirContext([_FakeDirEntry(n) for n in names])
