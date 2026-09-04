"""add quantity for exact-time scheduled publications"""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.add_column(
        "automation_settings",
        sa.Column("scheduled_send_quantity", sa.Integer(), server_default="10", nullable=False),
    )


def downgrade():
    op.drop_column("automation_settings", "scheduled_send_quantity")
