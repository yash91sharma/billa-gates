"""add structured prune statistics columns to backup_runs

restic 0.20.0 added `restic prune --json`, emitting bytes reclaimed, bytes
repacked, remaining repository size, remaining unused bytes, and packfile
counts. Store those scalar summary fields on `backup_runs` alongside the
backup-run metrics so prune runs report what space they freed.

Revision ID: 008
Revises: 007
Create Date: 2026-12-09
"""

import sqlalchemy as sa

from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("backup_runs") as batch_op:
        batch_op.add_column(
            sa.Column("prune_bytes_freed", sa.BigInteger(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("prune_bytes_repacked", sa.BigInteger(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("prune_bytes_remaining", sa.BigInteger(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("prune_bytes_remaining_unused", sa.BigInteger(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("prune_packs_removed", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("prune_packs_repacked", sa.Integer(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("backup_runs") as batch_op:
        batch_op.drop_column("prune_packs_repacked")
        batch_op.drop_column("prune_packs_removed")
        batch_op.drop_column("prune_bytes_remaining_unused")
        batch_op.drop_column("prune_bytes_remaining")
        batch_op.drop_column("prune_bytes_repacked")
        batch_op.drop_column("prune_bytes_freed")
