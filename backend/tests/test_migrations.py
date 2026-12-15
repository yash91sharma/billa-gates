"""Test database migrations.

The schema is defined by a single initial migration. These tests exercise
``alembic upgrade head`` against an empty database — the path a fresh
deployment takes — and verify the final shape matches what the app expects.
"""

import re
import tempfile
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy import inspect

import app.db.database as db_module
from alembic import command


@pytest.mark.asyncio
async def test_migration_creates_all_tables():
    """Verify migration creates all tables and columns."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        inspector = inspect(engine)

        # Verify tables exist. The `snapshots` table is intentionally absent
        # — restic is the source of truth (gaps.md C4-Alt).
        tables = set(inspector.get_table_names())
        expected_tables = {"backup_jobs", "backup_runs", "app_settings"}
        assert expected_tables.issubset(tables)
        assert "snapshots" not in tables, (
            "snapshots table must not be created — restic is the source of truth"
        )

        # Verify columns for each table
        job_cols = {col["name"] for col in inspector.get_columns("backup_jobs")}
        expected_job = {
            "id",
            "name",
            "source_label",
            "destination_label",
            "restic_password",
            "schedule_type",
            "schedule_value",
            "enabled",
            "retain_keep_last",
            "retain_keep_hourly",
            "retain_keep_daily",
            "retain_keep_weekly",
            "retain_keep_monthly",
            "retain_keep_yearly",
            "retain_keep_within",
            "retain_keep_within_hourly",
            "retain_keep_within_daily",
            "retain_keep_within_weekly",
            "retain_keep_within_monthly",
            "retain_keep_within_yearly",
            "exclude_patterns",
            "exclude_caches",
            "exclude_if_present",
            "one_file_system",
            "no_scan",
            "tags",
            "compression",
            "pack_size",
            "read_concurrency",
            "timeout_hours",
            "check_enabled",
            "check_mode",
            "check_subset_percent",
            "check_timeout_hours",
            "created_at",
            "updated_at",
        }
        assert expected_job.issubset(job_cols)

        run_cols = {col["name"] for col in inspector.get_columns("backup_runs")}
        expected_run = {
            "id",
            "job_id",
            "kind",
            "status",
            "reason",
            "started_at",
            "finished_at",
            "duration_seconds",
            "snapshot_id",
            "files_new",
            "files_changed",
            "files_unmodified",
            "dirs_new",
            "dirs_changed",
            "dirs_unmodified",
            "data_added_bytes",
            "data_added_packed_bytes",
            "total_bytes_processed",
            "backup_output",
            "error_output",
            "prune_status",
            "prune_error_output",
            "check_status",
            "check_error_output",
            "triggered_by",
        }
        assert expected_run.issubset(run_cols)

        settings_cols = {col["name"] for col in inspector.get_columns("app_settings")}
        expected_settings = {
            "id",
            "notify_on_start",
            "notify_on_success",
            "notify_on_failure",
            "notify_on_warning",
            "notify_on_verification",
            "restic_version",
            "default_job_timeout_hours",
            "keep_last_runs",
            "auto_unlock",
        }
        assert expected_settings.issubset(settings_cols)
        assert "ntfy_server_url" not in settings_cols
        assert "ntfy_topic" not in settings_cols
        assert "ntfy_token" not in settings_cols

        # Verify foreign keys
        # CASCADE, not just the FK: BackupJob.runs is passive_deletes, so the
        # database is what removes a deleted job's runs.
        assert any(
            fk["constrained_columns"] == ["job_id"]
            and (fk.get("options") or {}).get("ondelete") == "CASCADE"
            for fk in inspector.get_foreign_keys("backup_runs")
        ), "Missing FK: backup_runs.job_id ON DELETE CASCADE"

        engine.dispose()


@pytest.mark.asyncio
async def test_migration_allows_prune_kind_in_backup_runs():
    """`backup_runs.kind` must accept the value 'prune'. Prune runs reuse
    the BackupRun table with a `kind` discriminator (gaps.md H1) so the UI
    can show them alongside backup runs without a new table."""
    import uuid as _uuid

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        with engine.begin() as conn:
            job_id = str(_uuid.uuid4())
            conn.execute(
                sa.text(
                    "INSERT INTO backup_jobs (id, name, source_label, "
                    "destination_label, restic_password, schedule_type, "
                    "schedule_value, enabled, exclude_caches, one_file_system, "
                    "no_scan, check_enabled, created_at, updated_at) "
                    "VALUES (:id, 'j', 'src', 'dst', 'pw', 'interval', '1h', "
                    "1, 0, 0, 0, 0, '2026-01-01', '2026-01-01')"
                ),
                {"id": job_id},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO backup_runs (id, job_id, kind, status, "
                    "started_at, triggered_by) VALUES "
                    "(:id, :job_id, 'prune', 'success', "
                    "'2026-01-01', 'manual')"
                ),
                {"id": str(_uuid.uuid4()), "job_id": job_id},
            )
        engine.dispose()


@pytest.mark.asyncio
async def test_migration_allows_warning_status_in_backup_runs():
    """`backup_runs.status` must accept the value 'warning' (used for restic's
    exit code 3 / partial-backup case)."""
    import uuid as _uuid

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        with engine.begin() as conn:
            job_id = str(_uuid.uuid4())
            conn.execute(
                sa.text(
                    "INSERT INTO backup_jobs (id, name, source_label, "
                    "destination_label, restic_password, schedule_type, "
                    "schedule_value, enabled, exclude_caches, one_file_system, "
                    "no_scan, check_enabled, created_at, updated_at) "
                    "VALUES (:id, 'j', 'src', 'dst', 'pw', 'interval', '1h', "
                    "1, 0, 0, 0, 0, '2026-01-01', '2026-01-01')"
                ),
                {"id": job_id},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO backup_runs (id, job_id, status, "
                    "started_at, triggered_by) VALUES "
                    "(:id, :job_id, 'warning', '2026-01-01', 'manual')"
                ),
                {"id": str(_uuid.uuid4()), "job_id": job_id},
            )
        engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["auto", "off", "max", "fastest", "better"])
async def test_migration_allows_every_restic_compression_mode(mode):
    """`backup_jobs.compression` must hold all five zstd modes restic 0.20.0
    accepts. `fastest` and `better` (restic 0.19.0) are 7 and 6 characters,
    where the pre-0.19 enum sized the column at 4 — migration 002 widens it."""
    import uuid as _uuid

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        job_id = str(_uuid.uuid4())
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO backup_jobs (id, name, source_label, "
                    "destination_label, restic_password, schedule_type, "
                    "schedule_value, enabled, exclude_caches, one_file_system, "
                    "no_scan, check_enabled, compression, created_at, updated_at) "
                    "VALUES (:id, 'j', 'src', 'dst', 'pw', 'interval', '1h', "
                    "1, 0, 0, 0, 0, :mode, '2026-01-01', '2026-01-01')"
                ),
                {"id": job_id, "mode": mode},
            )
        with engine.begin() as conn:
            stored = conn.execute(
                sa.text("SELECT compression FROM backup_jobs WHERE id = :id"),
                {"id": job_id},
            ).scalar_one()
        assert stored == mode, f"compression {mode!r} did not round-trip"
        engine.dispose()


@pytest.mark.asyncio
async def test_migration_002_preserves_jobs_and_unique_constraint():
    """002 rebuilds backup_jobs (SQLite cannot ALTER a column type in place),
    so it must carry the rows and the (destination_label, name) uniqueness
    across the table copy. A silent constraint loss there would let two jobs
    address the same repository directory."""
    import uuid as _uuid

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        # Stop at 001, seed a pre-existing job, then upgrade across 002.
        command.upgrade(cfg, "001")

        engine = sa.create_engine(db_url, echo=False)
        insert_job = (
            "INSERT INTO backup_jobs (id, name, source_label, destination_label, "
            "restic_password, schedule_type, schedule_value, enabled, "
            "exclude_caches, one_file_system, no_scan, check_enabled, "
            "compression, created_at, updated_at) "
            "VALUES (:id, :name, 'src', 'main', 'pw', 'interval', '1h', "
            "1, 0, 0, 0, 0, 'max', '2026-01-01', '2026-01-01')"
        )
        with engine.begin() as conn:
            conn.execute(
                sa.text(insert_job), {"id": str(_uuid.uuid4()), "name": "Photos"}
            )
        engine.dispose()

        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        with engine.begin() as conn:
            rows = conn.execute(
                sa.text("SELECT name, compression FROM backup_jobs")
            ).all()
        assert rows == [("Photos", "max")], "002 lost pre-existing job rows"

        # The unique constraint must have survived the table rebuild.
        with pytest.raises(sa.exc.IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    sa.text(insert_job), {"id": str(_uuid.uuid4()), "name": "Photos"}
                )
        engine.dispose()


@pytest.mark.asyncio
async def test_migration_003_drops_source_subpath_and_preserves_jobs():
    """003 removes backup_jobs.source_subpath.

    SQLite cannot drop a column in place, so — like 002 — this rebuilds the
    table. The copy must carry the existing rows and the (destination_label,
    name) uniqueness across: a silent constraint loss there would let two jobs
    address the same repository directory.

    The column itself must actually be gone, not merely unused: the ORM/migration
    parity guard below compares the two column sets by equality, and a leftover
    column would also let a stale client's `source_subpath` reach the DB.
    """
    import uuid as _uuid

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        # Stop at 002 — the last revision where the column still exists — seed
        # a job, then upgrade across 003.
        command.upgrade(cfg, "002")

        engine = sa.create_engine(db_url, echo=False)
        insert_job = (
            "INSERT INTO backup_jobs (id, name, source_label, destination_label, "
            "restic_password, schedule_type, schedule_value, enabled, "
            "exclude_caches, one_file_system, no_scan, check_enabled, "
            "compression, created_at, updated_at) "
            "VALUES (:id, :name, 'src', 'main', 'pw', 'interval', '1h', "
            "1, 0, 0, 0, 0, 'max', '2026-01-01', '2026-01-01')"
        )
        with engine.begin() as conn:
            conn.execute(
                sa.text(insert_job), {"id": str(_uuid.uuid4()), "name": "Photos"}
            )
        engine.dispose()

        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        inspector = inspect(engine)
        job_cols = {col["name"] for col in inspector.get_columns("backup_jobs")}
        assert "source_subpath" not in job_cols, "003 did not drop source_subpath"

        with engine.begin() as conn:
            rows = conn.execute(sa.text("SELECT name FROM backup_jobs")).all()
        assert rows == [("Photos",)], "003 lost pre-existing job rows"

        # The unique constraint must have survived the table rebuild.
        with pytest.raises(sa.exc.IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    sa.text(insert_job), {"id": str(_uuid.uuid4()), "name": "Photos"}
                )
        engine.dispose()


@pytest.mark.asyncio
async def test_migration_schema_matches_orm_metadata():
    """The migration must produce the same table/column set as the ORM models."""
    from app.db.models import Base

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        engine = sa.create_engine(db_url, echo=False)
        inspector = inspect(engine)
        migrated_tables = set(inspector.get_table_names()) - {"alembic_version"}
        orm_tables = set(Base.metadata.tables.keys())
        assert migrated_tables == orm_tables, (
            f"migration/ORM table mismatch: "
            f"only-in-migration={migrated_tables - orm_tables} "
            f"only-in-orm={orm_tables - migrated_tables}"
        )

        for table_name in orm_tables:
            migrated_cols = {c["name"] for c in inspector.get_columns(table_name)}
            orm_cols = {c.name for c in Base.metadata.tables[table_name].columns}
            assert migrated_cols == orm_cols, (
                f"column mismatch in {table_name}: "
                f"only-in-migration={migrated_cols - orm_cols} "
                f"only-in-orm={orm_cols - migrated_cols}"
            )

        engine.dispose()


@pytest.mark.asyncio
async def test_migration_falls_back_to_app_database_url(monkeypatch):
    """env.py uses app.db.database.DATABASE_URL when no override is set.

    Prevents regression of the alembic/runtime URL split that caused migrations
    to write to /app/billa-gates.db while the app read from /app/data/billa-gates.db.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "fallback.db"
        monkeypatch.setattr(db_module, "DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
        monkeypatch.delenv("SQLALCHEMY_URL", raising=False)

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        # Deliberately do NOT call cfg.set_main_option — exercises the fallback.
        command.upgrade(cfg, "head")

        assert db_path.exists(), "alembic did not write to the app's DATABASE_URL"

        engine = sa.create_engine(f"sqlite:///{db_path}", echo=False)
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"backup_jobs", "backup_runs", "app_settings"}.issubset(tables)
        engine.dispose()


@pytest.mark.asyncio
async def test_migration_enum_values_match_orm():
    """Every enum value the ORM can persist must be declared in the migration.

    Column-name parity (test_migration_schema_matches_orm_metadata) does NOT
    catch *enum value* drift: SQLite stores these enums as plain VARCHAR with
    no CHECK constraint, so a value the migration forgot (e.g.
    RunStatus.canceled / RunReason.user_canceled) still writes fine on SQLite
    while silently diverging from the declared schema — and would be rejected
    the moment a CHECK constraint or a non-SQLite backend is introduced. This
    pins the migration's declared sa.Enum values to the ORM enums so they
    cannot drift apart again.
    """
    from app.db import models

    # Resolve the *effective* declaration across the whole revision chain, not
    # just 001: a later migration that widens an enum (002 adding the restic
    # 0.19 zstd modes) is the authority on that enum's final value set. Files
    # are read in revision order and later declarations win.
    #
    # Only each file's upgrade() body is parsed. A downgrade() necessarily names
    # the *old* value set too, and counting it would make a widening migration
    # look like it still declares the narrow enum.
    versions_dir = Path(__file__).parent.parent / "alembic" / "versions"
    declared: dict[str, set[str]] = {}
    for path in sorted(versions_dir.glob("[0-9]*.py")):
        upgrade_src = path.read_text().split("def downgrade")[0]
        # Extract {enum_name: {values}} from every sa.Enum("a", ..., name="x").
        for body, name in re.findall(
            r"sa\.Enum\((.*?)name=\"(\w+)\"", upgrade_src, re.S
        ):
            declared[name] = set(re.findall(r"\"([a-z_]+)\"", body))

    # SQLAlchemy derives each SAEnum `name` from the lowercased Python enum
    # class name, which is what the migration hard-codes.
    orm_enums = [
        models.ScheduleType,
        models.RunStatus,
        models.RunReason,
        models.RunKind,
        models.PruneStatus,
        models.CheckStatus,
        models.CheckMode,
        models.CompressionMode,
        models.TriggeredBy,
    ]
    for enum_cls in orm_enums:
        name = enum_cls.__name__.lower()
        assert name in declared, f"migration is missing sa.Enum(name={name!r})"
        orm_values = {e.value for e in enum_cls}
        assert declared[name] == orm_values, (
            f"enum value drift for {name!r}: "
            f"only-in-migration={declared[name] - orm_values} "
            f"only-in-orm={orm_values - declared[name]}"
        )


@pytest.mark.asyncio
async def test_migration_004_creates_and_drops_auth_tables():
    """004 adds admin and auth_session tables and downgrades cleanly."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "004")

        eng = sa.create_engine(db_url, echo=False)
        insp = inspect(eng)
        assert {"admin", "auth_session"}.issubset(set(insp.get_table_names()))
        admin_cols = {c["name"] for c in insp.get_columns("admin")}
        assert {
            "id",
            "password_hash",
            "totp_secret",
            "last_totp_step",
            "passkey_user_id",
            "created_at",
        } == admin_cols
        session_cols = {c["name"] for c in insp.get_columns("auth_session")}
        assert {
            "token_hash",
            "browser_hash",
            "created_at",
            "expires_at",
            "last_seen_at",
        } == session_cols
        eng.dispose()

        command.downgrade(cfg, "003")
        eng2 = sa.create_engine(db_url, echo=False)
        tables_after = set(inspect(eng2).get_table_names())
        assert "admin" not in tables_after
        assert "auth_session" not in tables_after
        assert "backup_jobs" in tables_after
        eng2.dispose()


@pytest.mark.asyncio
async def test_migration_005_creates_and_drops_passkey_table():
    """005 adds the passkey table and downgrades cleanly."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "005")

        eng = sa.create_engine(db_url, echo=False)
        insp = inspect(eng)
        assert "passkey" in set(insp.get_table_names())
        cols = {c["name"] for c in insp.get_columns("passkey")}
        assert {
            "id",
            "credential_id",
            "public_key",
            "sign_count",
            "rp_id",
            "transports",
            "backed_up",
            "label",
            "created_at",
            "last_used_at",
        } == cols
        eng.dispose()

        command.downgrade(cfg, "004")
        eng2 = sa.create_engine(db_url, echo=False)
        assert "passkey" not in set(inspect(eng2).get_table_names())
        eng2.dispose()


@pytest.mark.asyncio
async def test_migration_006_replaces_ntfy_with_web_push():
    """006 drops ntfy_* columns and adds vapid_config and push_subscription."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "006")

        eng = sa.create_engine(db_url, echo=False)
        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {"vapid_config", "push_subscription"}.issubset(tables)
        settings_cols = {c["name"] for c in insp.get_columns("app_settings")}
        assert "ntfy_server_url" not in settings_cols
        assert "ntfy_topic" not in settings_cols
        assert "ntfy_token" not in settings_cols
        assert "notify_on_failure" in settings_cols
        eng.dispose()

        command.downgrade(cfg, "005")
        eng2 = sa.create_engine(db_url, echo=False)
        insp2 = inspect(eng2)
        tables2 = set(insp2.get_table_names())
        assert "vapid_config" not in tables2
        assert "push_subscription" not in tables2
        assert "ntfy_topic" in {c["name"] for c in insp2.get_columns("app_settings")}
        eng2.dispose()


@pytest.mark.asyncio
async def test_migration_007_creates_and_drops_query_indexes():
    """007 adds production query indexes matching ORM metadata and downgrades."""
    from app.db.models import Base

    expected_by_table = {
        "backup_runs": {
            "ix_backup_runs_job_id_started_at",
            "ix_backup_runs_started_at",
            "ix_backup_runs_status",
        },
        "auth_session": {"ix_auth_session_expires_at"},
        "passkey": {"ix_passkey_rp_id"},
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        eng = sa.create_engine(db_url, echo=False)
        insp = inspect(eng)
        for table_name, expected in expected_by_table.items():
            migrated_idx = {idx["name"] for idx in insp.get_indexes(table_name)}
            orm_idx = {idx.name for idx in Base.metadata.tables[table_name].indexes}
            assert expected.issubset(migrated_idx), (
                f"missing indexes on {table_name}: {expected - migrated_idx}"
            )
            assert expected.issubset(orm_idx), (
                f"ORM missing indexes on {table_name}: {expected - orm_idx}"
            )
        eng.dispose()

        command.downgrade(cfg, "006")
        eng2 = sa.create_engine(db_url, echo=False)
        insp2 = inspect(eng2)
        for table_name, expected in expected_by_table.items():
            migrated_idx = {idx["name"] for idx in insp2.get_indexes(table_name)}
            assert expected.isdisjoint(migrated_idx), (
                f"downgrade left indexes on {table_name}: {expected & migrated_idx}"
            )
        eng2.dispose()


@pytest.mark.asyncio
async def test_migration_008_adds_and_drops_prune_stats_columns():
    """008 adds nullable prune_* stat columns to backup_runs, preserves existing
    rows with NULL stats, matches ORM metadata, and downgrades cleanly."""
    from app.db.models import Base

    expected_cols = {
        "prune_bytes_freed",
        "prune_bytes_repacked",
        "prune_bytes_remaining",
        "prune_bytes_remaining_unused",
        "prune_packs_removed",
        "prune_packs_repacked",
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_url = f"sqlite:///{db_path}"

        cfg = Config(Path(__file__).parent.parent / "alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "007")

        # Seed a legacy job + run before applying 008.
        eng0 = sa.create_engine(db_url, echo=False)
        with eng0.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO backup_jobs "
                    "(id, name, source_label, destination_label, restic_password, "
                    "schedule_type, schedule_value, enabled, exclude_caches, "
                    "one_file_system, no_scan, check_enabled, created_at, updated_at) "
                    "VALUES ('j1', 'Docs', 'docs', 'main', 'pw', 'interval', '6h', "
                    "1, 0, 0, 0, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )
            conn.execute(
                sa.text(
                    "INSERT INTO backup_runs "
                    "(id, job_id, kind, status, started_at, triggered_by) "
                    "VALUES ('r1', 'j1', 'prune', 'success', "
                    "'2026-01-01 00:00:00', 'manual')"
                )
            )
        eng0.dispose()

        command.upgrade(cfg, "head")

        eng = sa.create_engine(db_url, echo=False)
        insp = inspect(eng)
        cols = {c["name"]: c for c in insp.get_columns("backup_runs")}
        assert expected_cols.issubset(cols), (
            f"missing columns on backup_runs: {expected_cols - set(cols)}"
        )
        for name in expected_cols:
            assert cols[name]["nullable"] is True
        orm_cols = set(Base.metadata.tables["backup_runs"].columns.keys())
        assert expected_cols.issubset(orm_cols), (
            f"ORM missing columns on backup_runs: {expected_cols - orm_cols}"
        )
        with eng.connect() as conn:
            row = conn.execute(
                sa.text(
                    "SELECT prune_bytes_freed, prune_packs_removed "
                    "FROM backup_runs WHERE id = 'r1'"
                )
            ).one()
            assert row == (None, None)
        eng.dispose()

        command.downgrade(cfg, "007")
        eng2 = sa.create_engine(db_url, echo=False)
        insp2 = inspect(eng2)
        cols_after = {c["name"] for c in insp2.get_columns("backup_runs")}
        assert expected_cols.isdisjoint(cols_after), (
            f"downgrade left columns on backup_runs: {expected_cols & cols_after}"
        )
        eng2.dispose()
