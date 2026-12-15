"""Tests for /api/settings, /api/settings/restic-update-check, and /api/health."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import AppSettings


def _settings_payload(**overrides) -> dict:
    base = {
        "notify_on_start": True,
        "notify_on_success": True,
        "notify_on_failure": True,
        "notify_on_warning": True,
        "notify_on_verification": True,
        "default_job_timeout_hours": 24,
        "keep_last_runs": 100,
        "auto_unlock": True,
        "metadata_timeout_seconds": 600,
    }
    base.update(overrides)
    return base


async def test_get_settings_default_values(client):
    resp = await client.get("/api/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["notify_on_start"] is True
    assert data["notify_on_success"] is True
    assert data["notify_on_failure"] is True
    assert data["notify_on_warning"] is True
    assert data["notify_on_verification"] is True
    assert data["default_job_timeout_hours"] == 24
    assert data["keep_last_runs"] == 100
    assert data["auto_unlock"] is True
    assert data["metadata_timeout_seconds"] == 600
    assert "ntfy_server_url" not in data
    assert "ntfy_topic" not in data
    assert "ntfy_token" not in data


async def test_update_settings_valid(client):
    resp = await client.put(
        "/api/settings",
        json=_settings_payload(
            notify_on_start=False,
            notify_on_warning=False,
            notify_on_verification=False,
            default_job_timeout_hours=12,
            keep_last_runs=50,
            auto_unlock=False,
            metadata_timeout_seconds=300,
        ),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["notify_on_start"] is False
    assert data["notify_on_warning"] is False
    assert data["notify_on_verification"] is False
    assert data["default_job_timeout_hours"] == 12
    assert data["keep_last_runs"] == 50
    assert data["auto_unlock"] is False
    assert data["metadata_timeout_seconds"] == 300


async def test_update_settings_keep_last_runs_rejects_below_minimum(client):
    resp = await client.put("/api/settings", json=_settings_payload(keep_last_runs=0))
    assert resp.status_code == 422


async def test_update_settings_timeout_bounds(client):
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(default_job_timeout_hours=0)
        )
    ).status_code == 422
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(default_job_timeout_hours=169)
        )
    ).status_code == 422
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(default_job_timeout_hours=168)
        )
    ).status_code == 200


async def test_update_settings_metadata_timeout_bounds(client):
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(metadata_timeout_seconds=9)
        )
    ).status_code == 422
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(metadata_timeout_seconds=86401)
        )
    ).status_code == 422
    assert (
        await client.put(
            "/api/settings", json=_settings_payload(metadata_timeout_seconds=300)
        )
    ).status_code == 200


async def test_legacy_test_ntfy_route_is_removed(client):
    resp = await client.post("/api/settings/test-ntfy")
    assert resp.status_code in (404, 405)


# ── GET /api/settings/restic-update-check ────────────────────────────────────


async def _seed_restic_version(engine, version: str | None) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        row = await s.get(AppSettings, 1)
        if row is None:
            row = AppSettings(id=1, restic_version=version)
            s.add(row)
        else:
            row.restic_version = version
        await s.commit()


async def test_restic_update_check_up_to_date(client, engine):
    await _seed_restic_version(engine, "0.19.1")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"tag_name": "v0.19.1"}
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_http):
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.status_code == 200
    assert resp.json() == {
        "current": "0.19.1",
        "latest": "0.19.1",
        "update_available": False,
    }


async def test_restic_update_check_update_available(client, engine):
    await _seed_restic_version(engine, "0.19.0")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"tag_name": "v0.19.1"}
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_http):
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.status_code == 200
    assert resp.json()["update_available"] is True
    assert resp.json()["latest"] == "0.19.1"


@pytest.mark.parametrize(
    ("current", "tag", "expected"),
    [
        ("0.21.0", "v0.20.0", False),  # running newer than the latest release
        ("0.9.1", "v0.10.0", True),  # numeric, not string, order
        ("0.20.0", "v0.20.0", False),
        ("0.20.0-dev", "v0.20.0", True),  # unparseable: fall back to inequality
    ],
)
async def test_restic_update_check_compares_versions_not_strings(
    client, engine, current, tag, expected
):
    await _seed_restic_version(engine, current)
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"tag_name": tag}
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_http):
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.json()["update_available"] is expected


async def test_restic_update_check_github_unreachable(client, engine):
    await _seed_restic_version(engine, "0.19.1")
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.side_effect = RuntimeError("network down")

    with patch("httpx.AsyncClient", return_value=mock_http):
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.status_code == 200
    assert resp.json() == {
        "current": "0.19.1",
        "latest": None,
        "update_available": None,
    }


async def test_restic_update_check_missing_tag_and_bad_json(client, engine):
    await _seed_restic_version(engine, "0.19.1")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {}
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_http):
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.status_code == 200
    assert resp.json()["update_available"] is None

    mock_resp.json.side_effect = ValueError("bad json")
    with patch("httpx.AsyncClient", return_value=mock_http):
        resp2 = await client.get("/api/settings/restic-update-check")
    assert resp2.status_code == 200
    assert resp2.json()["update_available"] is None


async def test_restic_update_check_does_not_call_github_without_known_version(client):
    with patch("httpx.AsyncClient") as mock_cls:
        resp = await client.get("/api/settings/restic-update-check")
    assert resp.status_code == 200
    assert resp.json() == {"current": None, "latest": None, "update_available": None}
    mock_cls.assert_not_called()


# ── GET /api/health ──────────────────────────────────────────────────────────


async def test_health_response_shape_and_scheduler_state(client):
    with patch("app.api.routes.settings.scheduler_module.scheduler") as mock_sched:
        mock_sched.running = True
        resp = await client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["scheduler_running"] is True
    assert data["db_ok"] is True
    assert "restic_version" in data

    with patch("app.api.routes.settings.scheduler_module.scheduler") as mock_sched:
        mock_sched.running = False
        resp2 = await client.get("/api/health")
    assert resp2.status_code == 200
    assert resp2.json()["scheduler_running"] is False


async def test_health_reports_db_failure_without_erroring(client):
    from app.api.deps import get_session
    from app.main import app

    broken_session = AsyncMock()
    broken_session.execute.side_effect = RuntimeError("db locked")
    broken_session.get.side_effect = RuntimeError("db locked")

    async def _broken():
        yield broken_session

    prev = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = _broken
    try:
        resp = await client.get("/api/health")
    finally:
        if prev is not None:
            app.dependency_overrides[get_session] = prev
    assert resp.status_code == 200
    assert resp.json()["db_ok"] is False
    assert resp.json()["restic_version"] is None


async def test_get_or_create_settings_recovers_from_integrity_error(engine):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.api.routes.settings import _get_or_create_settings

    await _seed_restic_version(engine, "0.19.1")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    real_get = AsyncSession.get
    real_commit = AsyncSession.commit
    first_get = {"done": False}
    first_commit = {"done": False}

    async def racing_get(self, entity, ident, *a, **kw):
        if not first_get["done"]:
            first_get["done"] = True
            return None
        return await real_get(self, entity, ident, *a, **kw)

    async def racing_commit(self, *a, **kw):
        if not first_commit["done"]:
            first_commit["done"] = True
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint"))
        return await real_commit(self, *a, **kw)

    async with factory() as session:
        with (
            patch.object(AsyncSession, "get", racing_get),
            patch.object(AsyncSession, "commit", racing_commit),
        ):
            row = await _get_or_create_settings(session)
    assert row.restic_version == "0.19.1"
