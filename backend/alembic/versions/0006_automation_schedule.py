"""replace bulk publication with automation scheduling"""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("automation_settings")}

    for name, column in (
        ("run_all_day", sa.Column("run_all_day", sa.Boolean(), server_default=sa.false(), nullable=False)),
        ("allowed_start_minute", sa.Column("allowed_start_minute", sa.Integer(), server_default="480", nullable=False)),
        ("allowed_end_minute", sa.Column("allowed_end_minute", sa.Integer(), server_default="1320", nullable=False)),
    ):
        if name not in columns:
            op.add_column("automation_settings", column)

    if "allowed_start_hour" in columns and "allowed_end_hour" in columns:
        op.execute(
            "UPDATE automation_settings SET allowed_start_minute = allowed_start_hour * 60, "
            "allowed_end_minute = allowed_end_hour * 60"
        )
    op.alter_column("automation_settings", "run_all_day", server_default=sa.true())
    for name in ("allowed_start_hour", "allowed_end_hour"):
        if name in columns:
            op.drop_column("automation_settings", name)

    for old_name, new_name in (
        ("bulk_enabled", "scheduled_send_enabled"),
        ("bulk_hour", "scheduled_send_hour"),
        ("bulk_minute", "scheduled_send_minute"),
        ("bulk_last_run_at", "scheduled_send_last_run_at"),
    ):
        if old_name in columns and new_name not in columns:
            op.alter_column("automation_settings", old_name, new_column_name=new_name)
        elif old_name in columns:
            op.drop_column("automation_settings", old_name)

    if "bulk_quantity" in columns:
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
