"""add query indexes for backup_runs, auth_session, and passkey

Revision ID: 007
Revises: 006
Create Date: 2026-12-07
"""

from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_backup_runs_job_id_started_at",
        "backup_runs",
        ["job_id", "started_at"],
    )
    op.create_index(
        "ix_backup_runs_started_at",
        "backup_runs",
        ["started_at"],
    )
    op.create_index(
        "ix_backup_runs_status",
        "backup_runs",
        ["status"],
    )
    op.create_index(
        "ix_auth_session_expires_at",
        "auth_session",
        ["expires_at"],
    )
    op.create_index(
        "ix_passkey_rp_id",
        "passkey",
        ["rp_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_passkey_rp_id", table_name="passkey")
    op.drop_index("ix_auth_session_expires_at", table_name="auth_session")
    op.drop_index("ix_backup_runs_status", table_name="backup_runs")
    op.drop_index("ix_backup_runs_started_at", table_name="backup_runs")
    op.drop_index("ix_backup_runs_job_id_started_at", table_name="backup_runs")
