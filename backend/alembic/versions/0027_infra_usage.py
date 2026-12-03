"""Account for authorized minutes separately from cloud billing."""

from alembic import op

revision = "0027"
down_revision = "0026"


def upgrade():
    op.execute("""ALTER TABLE ofertabot_infra.nodes ADD COLUMN monthly_minutes integer
        CHECK (monthly_minutes > 0), ADD COLUMN reserve_minutes integer NOT NULL DEFAULT 5
        CHECK (reserve_minutes >= 0)""")
    op.execute("""CREATE TABLE ofertabot_infra.usage (
        name text REFERENCES ofertabot_infra.nodes(name), month date NOT NULL,
        minutes integer NOT NULL DEFAULT 0, last_slot bigint NOT NULL,
        PRIMARY KEY(name,month))""")
    op.execute(
        """ALTER TABLE ofertabot_infra.events ADD COLUMN notify_pending boolean NOT NULL DEFAULT false"""
    )


def downgrade():
    op.execute("ALTER TABLE ofertabot_infra.events DROP COLUMN notify_pending")
    op.execute("DROP TABLE ofertabot_infra.usage")
    op.execute(
        "ALTER TABLE ofertabot_infra.nodes DROP COLUMN monthly_minutes, DROP COLUMN reserve_minutes"
    )
