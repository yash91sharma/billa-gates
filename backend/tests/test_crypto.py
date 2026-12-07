"""Tests for app.core.crypto — scrypt + Fernet encryption at rest."""

import logging
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.crypto import (
    ENCRYPTED_PREFIX,
    KEYGEN_CMD,
    MIN_SECRET_KEY_LENGTH,
    SecretKeyError,
    open_secret,
    reseal_secrets,
    seal_secret,
)
from app.db.models import BackupJob, ScheduleType

TEST_KEY = SecretStr("a" * MIN_SECRET_KEY_LENGTH)
OTHER_KEY = SecretStr("b" * MIN_SECRET_KEY_LENGTH)


def test_seal_returns_plaintext_when_key_is_none():
    assert seal_secret("my-restic-pass", None) == "my-restic-pass"


def test_seal_and_open_round_trip():
    sealed = seal_secret("my-restic-pass", TEST_KEY)
    assert sealed.startswith(ENCRYPTED_PREFIX)
    assert "my-restic-pass" not in sealed
    assert open_secret(sealed, TEST_KEY) == "my-restic-pass"


def test_seal_uses_random_iv_per_call():
    first = seal_secret("same-secret", TEST_KEY)
    second = seal_secret("same-secret", TEST_KEY)
    assert first != second
    assert open_secret(first, TEST_KEY) == "same-secret"
    assert open_secret(second, TEST_KEY) == "same-secret"


def test_open_passes_plaintext_through():
    assert open_secret("plain-value", None) == "plain-value"
    assert open_secret("plain-value", TEST_KEY) == "plain-value"


def test_open_raises_when_key_missing_for_sealed_value():
    sealed = seal_secret("secret-pw", TEST_KEY)
    with pytest.raises(SecretKeyError, match="BG_SECRET_KEY"):
        open_secret(sealed, None)


def test_open_raises_on_wrong_key_or_corrupt_token():
    sealed = seal_secret("secret-pw", TEST_KEY)
    with pytest.raises(SecretKeyError):
        open_secret(sealed, OTHER_KEY)
    with pytest.raises(SecretKeyError):
        open_secret(f"{ENCRYPTED_PREFIX}not-valid-fernet", TEST_KEY)


@pytest.mark.asyncio
async def test_reseal_secrets_warns_when_key_is_none(engine, caplog):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    with caplog.at_level(logging.WARNING):
        count = await reseal_secrets(factory, None)
    assert count == 0
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "BG_SECRET_KEY" in joined
    assert KEYGEN_CMD in joined


@pytest.mark.asyncio
async def test_reseal_secrets_upgrades_plaintext_job_passwords(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    job_id = str(uuid.uuid4())
    async with factory() as session:
        session.add(
            BackupJob(
                id=job_id,
                name="Photos",
                source_label="photos",
                destination_label="main",
                restic_password="plaintext-password",
                schedule_type=ScheduleType.interval,
                schedule_value="6h",
                enabled=True,
            )
        )
        await session.commit()

    updated = await reseal_secrets(factory, TEST_KEY)
    assert updated == 1

    async with factory() as session:
        job = await session.get(BackupJob, job_id)
        assert job is not None
        assert job.restic_password.startswith(ENCRYPTED_PREFIX)
        assert open_secret(job.restic_password, TEST_KEY) == "plaintext-password"

    # Re-running is idempotent
    assert await reseal_secrets(factory, TEST_KEY) == 0


@pytest.mark.asyncio
async def test_reseal_secrets_logs_error_and_does_not_crash_on_wrong_key(
    engine, caplog
):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    job_id = str(uuid.uuid4())
    async with factory() as session:
        session.add(
            BackupJob(
                id=job_id,
                name="Docs",
                source_label="documents",
                destination_label="main",
                restic_password=seal_secret("pw-1", TEST_KEY),
                schedule_type=ScheduleType.interval,
                schedule_value="6h",
                enabled=True,
            )
        )
        await session.commit()

    # Wrong key does not crash startup, and logs an ERROR naming BG_SECRET_KEY
    # so the misconfiguration is caught immediately rather than on first run.
    with caplog.at_level(logging.ERROR):
        count = await reseal_secrets(factory, OTHER_KEY)
    assert count == 0
    error_msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("BG_SECRET_KEY" in m for m in error_msgs), (
        f"Expected ERROR mentioning BG_SECRET_KEY, got: {error_msgs}"
    )


@pytest.mark.asyncio
async def test_job_create_and_update_seal_and_open_restic_password(
    client, db_session, tmp_path, monkeypatch
):
    from app.core.config import Settings

    src = tmp_path / "sources" / "documents"
    dst = tmp_path / "destinations" / "main"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / ".billa_gates_check").touch()
    (dst / ".billa_gates_check").touch()

    fake_settings = Settings(_env_file=None, bg_secret_key=TEST_KEY)

    with (
        patch("app.api.routes.jobs._SOURCES_ROOT", str(tmp_path / "sources")),
        patch("app.api.routes.jobs._DESTINATIONS_ROOT", str(tmp_path / "destinations")),
        patch("app.core.config.settings", fake_settings),
        patch("app.api.routes.jobs.scheduler_module.scheduler") as mock_sched,
    ):
        mock_sched.running = False
        resp = await client.post(
            "/api/jobs",
            json={
                "name": "EncryptedJob",
                "source_label": "documents",
                "destination_label": "main",
                "restic_password": "my-secret-password",
                "schedule_type": "interval",
                "schedule_value": "6h",
                "enabled": True,
            },
        )
        assert resp.status_code == 201
        job_id = resp.json()["id"]
        assert resp.json()["restic_password"] is None

        # Verify stored ciphertext in DB
        job = await db_session.get(BackupJob, job_id)
        assert job is not None
        assert job.restic_password.startswith(ENCRYPTED_PREFIX)
        assert open_secret(job.restic_password, TEST_KEY) == "my-secret-password"

        # Re-sending identical plaintext password on PUT is a no-op (200)
        put_ok = await client.put(
            f"/api/jobs/{job_id}",
            json={"restic_password": "my-secret-password", "enabled": False},
        )
        assert put_ok.status_code == 200

        # Sending a different plaintext password on PUT is still rejected (422)
        put_bad = await client.put(
            f"/api/jobs/{job_id}",
            json={"restic_password": "wrong-password"},
        )
        assert put_bad.status_code == 422

        # Snapshot listing passes the DECRYPTED plaintext password to restic
        with patch(
            "app.api.routes.jobs.snapshot_listing.list_snapshots",
            new=AsyncMock(return_value=[]),
        ) as mock_list:
            snap_resp = await client.get(f"/api/jobs/{job_id}/snapshots")
            assert snap_resp.status_code == 200
            assert mock_list.call_args.args[1] == "my-secret-password"

        # Unlock passes the DECRYPTED plaintext password to restic
        with (
            patch(
                "app.api.routes.jobs._describe_locks",
                new=AsyncMock(return_value=[]),
            ) as mock_desc,
            patch(
                "app.api.routes.jobs.restic.restic_unlock",
                new=AsyncMock(return_value=(0, "ok", "")),
            ) as mock_unlock,
        ):
            unlock_resp = await client.post(f"/api/jobs/{job_id}/unlock")
            assert unlock_resp.status_code == 200
            assert mock_desc.call_args.args[1] == "my-secret-password"
            assert mock_unlock.call_args.kwargs["password"] == "my-secret-password"
