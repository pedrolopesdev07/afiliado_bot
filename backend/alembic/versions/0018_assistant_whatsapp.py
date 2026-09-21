"""Assistant history and independent WhatsApp queue."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0018"
down_revision = "0017"


def common():
    return [sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def ref(name, target, **kw):
    return sa.Column(name, pg.UUID(as_uuid=True), sa.ForeignKey(target), nullable=False, **kw)


def upgrade():
    op.create_table("assistant_messages", *common(), ref("user_id", "users.id", index=True),
                    sa.Column("role", sa.String(20), nullable=False), sa.Column("content", sa.Text(), nullable=False),
                    sa.Column("sources", pg.JSONB(), nullable=False))
    op.create_table("whatsapp_accounts", *common(), ref("user_id", "users.id", index=True),
                    sa.Column("nickname", sa.String(100), nullable=False), sa.Column("phone_number", sa.String(40)),
                    sa.Column("status", sa.String(30), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False),
                    sa.Column("daily_limit", sa.Integer(), nullable=False), sa.Column("hourly_limit", sa.Integer(), nullable=False),
                    sa.Column("min_interval_seconds", sa.Integer(), nullable=False),
                    sa.Column("start_hour", sa.Integer(), nullable=False), sa.Column("end_hour", sa.Integer(), nullable=False),
                    sa.Column("restricted_until", sa.DateTime(timezone=True)), sa.Column("last_connected_at", sa.DateTime(timezone=True)))
    op.create_table("whatsapp_events", *common(), ref("account_id", "whatsapp_accounts.id", index=True),
                    sa.Column("kind", sa.String(40), nullable=False), sa.Column("detail", sa.String(500), nullable=False))
    op.create_table("whatsapp_destinations", *common(), ref("user_id", "users.id", index=True),
                    ref("account_id", "whatsapp_accounts.id"), sa.Column("group_id", sa.String(100), nullable=False),
                    sa.Column("name", sa.String(200), nullable=False), sa.Column("active", sa.Boolean(), nullable=False),
                    sa.UniqueConstraint("account_id", "group_id"))
    op.create_table("whatsapp_publications", *common(), ref("user_id", "users.id", index=True),
                    ref("account_id", "whatsapp_accounts.id", index=True), ref("destination_id", "whatsapp_destinations.id"),
                    ref("offer_id", "offers.id"), sa.Column("group_id", sa.String(100), nullable=False),
                    sa.Column("request_key", sa.String(36), nullable=False), sa.Column("text", sa.Text(), nullable=False),
                    sa.Column("status", sa.String(30), nullable=False, index=True),
                    sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("sent_at", sa.DateTime(timezone=True)),
                    sa.Column("message_id", sa.String(150)), sa.Column("error", sa.String(500)),
                    sa.UniqueConstraint("user_id", "request_key", "group_id"))


def downgrade():
    for name in ("whatsapp_publications", "whatsapp_destinations", "whatsapp_events", "whatsapp_accounts", "assistant_messages"):
        op.drop_table(name)
