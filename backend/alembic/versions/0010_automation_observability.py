"""automation deduplication and runtime heartbeat"""

import sqlalchemy as sa

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.add_column(
        "automation_settings",
        sa.Column("repeat_block_days", sa.Integer(), server_default="30", nullable=False),
    )
    op.add_column(
        "automation_settings",
        sa.Column("last_worker_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "automation_settings",
        sa.Column("last_scheduler_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("automation_settings", "last_scheduler_heartbeat_at")
    op.drop_column("automation_settings", "last_worker_heartbeat_at")
    op.drop_column("automation_settings", "repeat_block_days")
