"""Persistent affiliate link batches and publication controls."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    if "link_import_batches" not in tables:
        op.create_table(
            "link_import_batches",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("name", sa.String(150), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("minimum_interval_minutes", sa.Integer(), nullable=False, server_default="15"),
            sa.Column("maximum_interval_minutes", sa.Integer(), nullable=False, server_default="15"),
            sa.Column("hourly_limit", sa.Integer(), nullable=False, server_default="4"),
            sa.Column("run_all_day", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("allowed_start_minute", sa.Integer(), nullable=False, server_default="480"),
            sa.Column("allowed_end_minute", sa.Integer(), nullable=False, server_default="1320"),
            sa.Column("repeat_block_days", sa.Integer(), nullable=False, server_default="30"),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("link_import_batches")}
    if "ix_link_import_batches_user_id" not in indexes:
        op.create_index("ix_link_import_batches_user_id", "link_import_batches", ["user_id"])

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "link_import_items" not in tables:
        op.create_table(
            "link_import_items",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "batch_id", UUID(as_uuid=True), sa.ForeignKey("link_import_batches.id"), nullable=False
            ),
            sa.Column("url", sa.String(2048), nullable=False),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("offer_id", UUID(as_uuid=True), sa.ForeignKey("offers.id")),
            sa.Column("error", sa.Text()),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.UniqueConstraint("batch_id", "url"),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("link_import_items")}
    if "ix_link_import_items_batch_id" not in indexes:
        op.create_index("ix_link_import_items_batch_id", "link_import_items", ["batch_id"])

    queue_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("publication_queue")}
    if "link_batch_id" not in queue_columns:
        op.add_column(
            "publication_queue", sa.Column("link_batch_id", UUID(as_uuid=True), nullable=True)
        )
    queue_foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys("publication_queue")
    if not any(
        foreign_key.get("constrained_columns") == ["link_batch_id"]
        and foreign_key.get("referred_table") == "link_import_batches"
        for foreign_key in queue_foreign_keys
    ):
        op.create_foreign_key(
            "fk_queue_link_batch", "publication_queue", "link_import_batches", ["link_batch_id"], ["id"]
        )


def downgrade():
    op.drop_constraint("fk_queue_link_batch", "publication_queue", type_="foreignkey")
    op.drop_column("publication_queue", "link_batch_id")
    op.drop_table("link_import_items")
    op.drop_table("link_import_batches")
