"""Remove the retired Instagram automation schema."""

from alembic import op

revision = "0022"
down_revision = "0021"


def upgrade():
    op.execute("DROP TABLE IF EXISTS instagram_replies")
    op.execute("DROP TABLE IF EXISTS instagram_rules")
    op.execute("DROP TABLE IF EXISTS instagram_oauth_states")
    op.execute("DROP TABLE IF EXISTS instagram_accounts")


def downgrade():
    raise NotImplementedError("The removed Instagram integration schema cannot be restored.")
