"""Protect owner sessions and deny the Supabase Data API access to application tables."""
import sqlalchemy as sa

from alembic import op

revision = "0023"
down_revision = "0022"

# Only application-owned relations. Supabase may share the database with other apps.
TABLES = (
    "users telegram_bots telegram_destinations products offers publications message_templates "
    "automation_settings mining_rules marketplace_categories product_candidates commission_rates "
    "price_history stock_history publication_queue link_import_batches link_import_items scan_runs "
    "system_events affiliate_selections mercado_livre_captures aliexpress_captures affiliate_batches "
    "affiliate_selection_items whatsapp_accounts whatsapp_events whatsapp_destinations "
    "whatsapp_publications assistant_messages alembic_version"
).split()


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    existing = {c["name"] for c in inspector.get_columns("users")}
    for column in (
        sa.Column("session_digest", sa.String(64)),
        sa.Column("session_until", sa.DateTime(timezone=True)),
        sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retry_after", sa.DateTime(timezone=True)),
        sa.Column("last_totp_step", sa.Integer()),
    ):
        if column.name not in existing:
            op.add_column("users", column)
    if connection.dialect.name == "postgresql":
        roles = connection.execute(sa.text(
            "SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated')"
        )).scalars().all()
        for table in TABLES:
            if inspector.has_table(table):
                op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
                op.execute(f'REVOKE ALL ON TABLE "{table}" FROM PUBLIC')
                for role in roles:
                    op.execute(f'REVOKE ALL ON TABLE "{table}" FROM "{role}"')


def downgrade():
    for column in ("session_digest", "session_until", "failed_logins", "retry_after", "last_totp_step"):
        op.drop_column("users", column)

