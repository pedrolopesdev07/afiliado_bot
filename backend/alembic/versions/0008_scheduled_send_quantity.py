"""add quantity for exact-time scheduled publications"""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("automation_settings")}
    if "scheduled_send_quantity" not in columns:
        op.add_column(
            "automation_settings",
            sa.Column("scheduled_send_quantity", sa.Integer(), server_default="10", nullable=False),
        )


def downgrade():
    op.drop_column("automation_settings", "scheduled_send_quantity")
