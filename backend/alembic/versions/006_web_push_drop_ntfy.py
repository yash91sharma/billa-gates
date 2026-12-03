"""replace ntfy columns with Web Push vapid_config and push_subscription tables

Revision ID: 006
Revises: 005
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("app_settings") as batch_op:
        batch_op.drop_column("ntfy_server_url")
        batch_op.drop_column("ntfy_topic")
        batch_op.drop_column("ntfy_token")

    op.create_table(
        "vapid_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_key", sa.String(length=256), nullable=False),
        sa.Column("private_key", sa.String(length=512), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "push_subscription",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("endpoint_hash", sa.String(length=64), nullable=False),
        sa.Column("endpoint", sa.String(length=4096), nullable=False),
        sa.Column("p256dh", sa.String(length=1024), nullable=False),
        sa.Column("auth", sa.String(length=512), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint_hash"),
    )


def downgrade() -> None:
    op.drop_table("push_subscription")
    op.drop_table("vapid_config")

    with op.batch_alter_table("app_settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "ntfy_server_url",
                sa.String(length=512),
                nullable=False,
                server_default="https://ntfy.sh",
            )
        )
        batch_op.add_column(
            sa.Column(
                "ntfy_topic",
                sa.String(length=64),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(
            sa.Column("ntfy_token", sa.String(length=512), nullable=True)
        )
