"""initial schema"""

from alembic import op
from app.db.base import Base

revision = "0001"
down_revision = None

TABLES = ["users", "telegram_bots", "telegram_destinations", "products", "offers", "publications", "message_templates"]


def upgrade():
    bind = op.get_bind()
    for name in TABLES:
        Base.metadata.tables[name].create(bind=bind, checkfirst=True)


def downgrade():
    bind = op.get_bind()
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind=bind, checkfirst=True)
