"""Publication preferences and individual scheduling."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade():
    op.add_column("automation_settings", sa.Column("publication_policy", JSONB(), nullable=False,
                                                   server_default=sa.text("'{}'::jsonb")))
    op.add_column("publication_queue", sa.Column("scheduled_for", sa.DateTime(timezone=True)))
    op.add_column("publication_queue", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.create_index("ix_publication_queue_due", "publication_queue", ["status", "available_at"])


def downgrade():
    op.drop_index("ix_publication_queue_due", table_name="publication_queue")
    op.drop_column("publication_queue", "expires_at")
    op.drop_column("publication_queue", "scheduled_for")
    op.drop_column("automation_settings", "publication_policy")
