"""replace bulk publication with automation scheduling"""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.add_column("automation_settings", sa.Column("run_all_day", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("automation_settings", sa.Column("allowed_start_minute", sa.Integer(), server_default="480", nullable=False))
    op.add_column("automation_settings", sa.Column("allowed_end_minute", sa.Integer(), server_default="1320", nullable=False))
    op.execute("UPDATE automation_settings SET allowed_start_minute = allowed_start_hour * 60, allowed_end_minute = allowed_end_hour * 60")
    op.alter_column("automation_settings", "run_all_day", server_default=sa.true())
    op.drop_column("automation_settings", "allowed_start_hour")
    op.drop_column("automation_settings", "allowed_end_hour")
    op.alter_column("automation_settings", "bulk_enabled", new_column_name="scheduled_send_enabled")
    op.alter_column("automation_settings", "bulk_hour", new_column_name="scheduled_send_hour")
    op.alter_column("automation_settings", "bulk_minute", new_column_name="scheduled_send_minute")
    op.alter_column("automation_settings", "bulk_last_run_at", new_column_name="scheduled_send_last_run_at")
    op.drop_column("automation_settings", "bulk_quantity")


def downgrade():
    op.add_column("automation_settings", sa.Column("bulk_quantity", sa.Integer(), server_default="10", nullable=False))
    op.alter_column("automation_settings", "scheduled_send_last_run_at", new_column_name="bulk_last_run_at")
    op.alter_column("automation_settings", "scheduled_send_minute", new_column_name="bulk_minute")
    op.alter_column("automation_settings", "scheduled_send_hour", new_column_name="bulk_hour")
    op.alter_column("automation_settings", "scheduled_send_enabled", new_column_name="bulk_enabled")
    op.add_column("automation_settings", sa.Column("allowed_start_hour", sa.Integer(), server_default="8", nullable=False))
    op.add_column("automation_settings", sa.Column("allowed_end_hour", sa.Integer(), server_default="22", nullable=False))
    op.execute("UPDATE automation_settings SET allowed_start_hour = allowed_start_minute / 60, allowed_end_hour = allowed_end_minute / 60")
    op.drop_column("automation_settings", "allowed_start_minute")
    op.drop_column("automation_settings", "allowed_end_minute")
    op.drop_column("automation_settings", "run_all_day")
