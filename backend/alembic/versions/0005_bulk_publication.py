"""daily bulk publication settings"""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.add_column(
        "automation_settings",
        sa.Column("bulk_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "automation_settings",
        sa.Column("bulk_quantity", sa.Integer(), server_default="10", nullable=False),
    )
    op.add_column(
        "automation_settings",
        sa.Column("bulk_hour", sa.Integer(), server_default="12", nullable=False),
    )
    op.add_column(
        "automation_settings",
        sa.Column("bulk_minute", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "automation_settings",
        sa.Column("bulk_last_run_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("automation_settings", "bulk_last_run_at")
    op.drop_column("automation_settings", "bulk_minute")
    op.drop_column("automation_settings", "bulk_hour")
    op.drop_column("automation_settings", "bulk_quantity")
    op.drop_column("automation_settings", "bulk_enabled")
