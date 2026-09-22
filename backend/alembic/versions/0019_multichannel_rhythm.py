"""Selected WhatsApp destinations and automation scheduling."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0019"
down_revision = "0018"


def upgrade():
    op.add_column("whatsapp_destinations", sa.Column("selected", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("whatsapp_publications", sa.Column("candidate_id", pg.UUID(as_uuid=True), sa.ForeignKey("product_candidates.id")))
    op.add_column("whatsapp_publications", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.add_column("whatsapp_publications", sa.Column("priority", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    for column in ("priority", "expires_at", "candidate_id"):
        op.drop_column("whatsapp_publications", column)
    op.drop_column("whatsapp_destinations", "selected")
