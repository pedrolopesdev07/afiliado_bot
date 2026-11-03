"""Publication preferences and individual scheduling."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    additions = (
        ("automation_settings", "publication_policy", sa.Column(
            "publication_policy", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        )),
        ("publication_queue", "scheduled_for", sa.Column("scheduled_for", sa.DateTime(timezone=True))),
        ("publication_queue", "expires_at", sa.Column("expires_at", sa.DateTime(timezone=True))),
    )
    columns_by_table = {}
    for table, name, column in additions:
        if table not in columns_by_table:
            columns_by_table[table] = {item["name"] for item in inspector.get_columns(table)}
        if name not in columns_by_table[table]:
            op.add_column(table, column)

    indexes = {index["name"] for index in inspector.get_indexes("publication_queue")}
    if "ix_publication_queue_due" not in indexes:
        op.create_index("ix_publication_queue_due", "publication_queue", ["status", "available_at"])


def downgrade():
    op.drop_index("ix_publication_queue_due", table_name="publication_queue")
    op.drop_column("publication_queue", "expires_at")
    op.drop_column("publication_queue", "scheduled_for")
    op.drop_column("automation_settings", "publication_policy")
