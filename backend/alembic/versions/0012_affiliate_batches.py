"""Ordered Mercado Livre selections and atomic affiliate batches."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0012"
down_revision = "0011"


def timestamps():
    return [
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for name in ("created_at", "updated_at")
    ]


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "user_id" not in {column["name"] for column in inspector.get_columns("offers")}:
        op.add_column(
            "offers", sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"))
        )
        op.create_index("ix_offers_user_id", "offers", ["user_id"])
    # Only assign legacy offers when their existing publication/queue proves one owner.
    op.execute("""
        WITH owners AS (
            SELECT offer_id, user_id FROM publication_queue WHERE user_id IS NOT NULL
            UNION SELECT p.offer_id, b.user_id FROM publications p
            JOIN telegram_bots b ON b.id = p.bot_id
        ), unambiguous AS (
            SELECT offer_id, min(user_id::text)::uuid AS user_id FROM owners
            GROUP BY offer_id HAVING count(DISTINCT user_id) = 1
        ) UPDATE offers o SET user_id = u.user_id FROM unambiguous u WHERE o.id = u.offer_id
    """)
    # A singleton installation has one unambiguous owner, including never-published drafts.
    op.execute("""UPDATE offers SET user_id = (SELECT id FROM users LIMIT 1)
                  WHERE user_id IS NULL AND (SELECT count(*) FROM users) = 1""")
    if "discovery_metadata" not in {
        column["name"] for column in inspector.get_columns("product_candidates")
    }:
        op.add_column(
            "product_candidates",
            sa.Column("discovery_metadata", pg.JSONB(), nullable=False, server_default="{}"),
        )
    op.create_table(
        "affiliate_selections",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_affiliate_selections_user_id", "affiliate_selections", ["user_id"])
    op.create_table(
        "affiliate_batches",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "selection_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("affiliate_selections.id"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("input_digest", sa.String(64)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("selection_id", "number"),
        sa.CheckConstraint("number > 0"),
        *timestamps(),
    )
    op.create_table(
        "affiliate_selection_items",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "selection_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("affiliate_selections.id"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("product_candidates.id"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("batch_id", pg.UUID(as_uuid=True), sa.ForeignKey("affiliate_batches.id")),
        sa.Column("batch_position", sa.Integer()),
        sa.Column("snapshot", pg.JSONB(), nullable=False),
        sa.Column("affiliate_url", sa.Text()),
        sa.Column("offer_id", pg.UUID(as_uuid=True), sa.ForeignKey("offers.id"), unique=True),
        sa.UniqueConstraint("selection_id", "candidate_id"),
        sa.UniqueConstraint("selection_id", "sequence"),
        sa.UniqueConstraint("batch_id", "batch_position"),
        sa.CheckConstraint("sequence > 0"),
        sa.CheckConstraint(
            "(batch_id IS NULL AND batch_position IS NULL) OR (batch_id IS NOT NULL AND batch_position > 0)"
        ),
    )


def downgrade():
    op.drop_table("affiliate_selection_items")
    op.drop_table("affiliate_batches")
    op.drop_table("affiliate_selections")
    op.drop_column("product_candidates", "discovery_metadata")
    op.drop_index("ix_offers_user_id", table_name="offers")
    op.drop_column("offers", "user_id")
