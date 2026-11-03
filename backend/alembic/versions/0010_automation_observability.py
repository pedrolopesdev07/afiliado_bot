"""automation deduplication and runtime heartbeat"""

import sqlalchemy as sa

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("automation_settings")}
    for name, column in (
        ("repeat_block_days", sa.Column("repeat_block_days", sa.Integer(), server_default="30", nullable=False)),
        ("last_worker_heartbeat_at", sa.Column("last_worker_heartbeat_at", sa.DateTime(timezone=True), nullable=True)),
        ("last_scheduler_heartbeat_at", sa.Column("last_scheduler_heartbeat_at", sa.DateTime(timezone=True), nullable=True)),
    ):
        if name not in columns:
            op.add_column("automation_settings", column)


def downgrade():
    op.drop_column("automation_settings", "last_scheduler_heartbeat_at")
    op.drop_column("automation_settings", "last_worker_heartbeat_at")
    op.drop_column("automation_settings", "repeat_block_days")
