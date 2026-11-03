"""persist automation filters and scheduled slots"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "scheduled_slots" not in {column["name"] for column in inspector.get_columns("automation_settings")}:
        op.add_column(
            "automation_settings",
            sa.Column(
                "scheduled_slots",
                postgresql.JSONB(),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
        )
    if "filters" not in {column["name"] for column in inspector.get_columns("mining_rules")}:
        op.add_column(
            "mining_rules",
            sa.Column(
                "filters",
                postgresql.JSONB(),
                server_default=sa.text("'{}'::jsonb"),
                nullable=False,
            ),
        )


def downgrade():
    op.drop_column("mining_rules", "filters")
    op.drop_column("automation_settings", "scheduled_slots")
