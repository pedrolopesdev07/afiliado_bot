"""Persist provider reports and reserve one free-tier start per operating day."""

from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade():
    op.execute("""ALTER TABLE ofertabot_infra.nodes ADD COLUMN telemetry jsonb, ADD COLUMN power_state text,
        ADD COLUMN provider_seen timestamptz, ADD COLUMN provider_deadline timestamptz,
        ADD COLUMN free_verified boolean, ADD COLUMN last_start_day date,
        ADD COLUMN cooldown_until timestamptz, ADD COLUMN last_command text""")


def downgrade():
    for column in (
        "telemetry",
        "power_state",
        "provider_seen",
        "provider_deadline",
        "free_verified",
        "last_start_day",
        "cooldown_until",
        "last_command",
    ):
        op.execute(f"ALTER TABLE ofertabot_infra.nodes DROP COLUMN {column}")
