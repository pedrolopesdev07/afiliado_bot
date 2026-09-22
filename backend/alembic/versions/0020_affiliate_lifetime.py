"""Record affiliate link generation time independently of queue scheduling."""
import sqlalchemy as sa

from alembic import op

revision = "0020"
down_revision = "0019"


def upgrade():
    for table in ("offers", "product_candidates"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS affiliate_generated_at TIMESTAMPTZ")
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS affiliate_registered_at TIMESTAMPTZ")
    op.execute("ALTER TABLE automation_settings DROP COLUMN IF EXISTS ai_enabled")
    # Historical timestamps remain unknown. The UI explicitly marks the creation-date fallback.
    # Retain the retired assistant history; removing a feature must not erase stored user data.


def downgrade():
    op.add_column("automation_settings", sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    for table in ("product_candidates", "offers"):
        op.drop_column(table, "affiliate_registered_at")
        op.drop_column(table, "affiliate_generated_at")
