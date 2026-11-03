"""automation and curation tables"""

from alembic import op
from app.db.base import Base

revision = "0002"
down_revision = "0001"

TABLES = [
    "automation_settings",
    "mining_rules",
    "product_candidates",
    "price_history",
    "stock_history",
    "link_import_batches",
    "publication_queue",
    "system_events",
]


def upgrade():
    bind = op.get_bind()
    for name in TABLES:
        Base.metadata.tables[name].create(bind=bind, checkfirst=True)


def downgrade():
    bind = op.get_bind()
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind=bind, checkfirst=True)
