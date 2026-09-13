"""AliExpress browser capture batches."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade():
    op.create_table(
        "aliexpress_captures",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("capture_key", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("items", pg.JSONB(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("selection_id", pg.UUID(as_uuid=True), sa.ForeignKey("affiliate_selections.id")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("user_id", "capture_key"),
    )
    op.create_index("ix_aliexpress_captures_user_id", "aliexpress_captures", ["user_id"])


def downgrade():
    op.drop_index("ix_aliexpress_captures_user_id", table_name="aliexpress_captures")
    op.drop_table("aliexpress_captures")
