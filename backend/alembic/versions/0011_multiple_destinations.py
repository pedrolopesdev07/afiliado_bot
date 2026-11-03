"""allow automation rules to publish to multiple destinations"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("mining_rules")}
    if "destination_ids" not in columns:
        op.add_column(
            "mining_rules",
            sa.Column("destination_ids", postgresql.JSONB(), server_default="[]", nullable=False),
        )
    op.execute(
        "UPDATE mining_rules SET destination_ids = jsonb_build_array(destination_id::text) "
        "WHERE destination_id IS NOT NULL"
    )


def downgrade():
    op.drop_column("mining_rules", "destination_ids")
