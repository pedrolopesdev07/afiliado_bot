"""official marketplace scanner and safe automation queue"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    columns = {table: {x["name"] for x in inspector.get_columns(table)} for table in ("mining_rules", "product_candidates", "publication_queue")}
    candidate_constraints = inspector.get_unique_constraints("product_candidates")
    candidate_uniques = {x["name"] for x in candidate_constraints}
    candidate_unique_columns = {tuple(x["column_names"]) for x in candidate_constraints}
    if "product_candidates_marketplace_external_id_key" in candidate_uniques:
        op.drop_constraint("product_candidates_marketplace_external_id_key", "product_candidates", type_="unique")
    if ("user_id", "marketplace", "external_id") not in candidate_unique_columns:
        op.create_unique_constraint("uq_candidate_owner_external", "product_candidates", ["user_id", "marketplace", "external_id"])
    additions = {
        "mining_rules": [sa.Column("next_run_at", sa.DateTime(timezone=True)), sa.Column("bot_id", postgresql.UUID(as_uuid=True)), sa.Column("destination_id", postgresql.UUID(as_uuid=True))],
        "product_candidates": [sa.Column("source_rule_id", postgresql.UUID(as_uuid=True)), sa.Column("message_text", sa.Text()), sa.Column("score_details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False), sa.Column("last_seen_at", sa.DateTime(timezone=True))],
        "publication_queue": [sa.Column("user_id", postgresql.UUID(as_uuid=True)), sa.Column("candidate_id", postgresql.UUID(as_uuid=True)), sa.Column("idempotency_key", sa.String(255))],
    }
    for table, new_columns in additions.items():
        for column in new_columns:
            if column.name not in columns[table]:
                op.add_column(table, column)
    foreign_keys = {table: {tuple(x.get("constrained_columns") or []) for x in inspector.get_foreign_keys(table)} for table in columns}
    relations = (("fk_rule_bot", "mining_rules", "telegram_bots", "bot_id"), ("fk_rule_destination", "mining_rules", "telegram_destinations", "destination_id"), ("fk_candidate_rule", "product_candidates", "mining_rules", "source_rule_id"), ("fk_queue_user", "publication_queue", "users", "user_id"), ("fk_queue_candidate", "publication_queue", "product_candidates", "candidate_id"))
    for name, table, remote, local in relations:
        if (local,) not in foreign_keys[table]:
            op.create_foreign_key(name, table, remote, [local], ["id"])
    queue_uniques = {tuple(x["column_names"]) for x in inspector.get_unique_constraints("publication_queue")}
    if ("idempotency_key",) not in queue_uniques:
        op.create_unique_constraint("uq_queue_idempotency", "publication_queue", ["idempotency_key"])
    op.create_table(
        "mercado_livre_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), unique=True, nullable=False),
        sa.Column("external_user_id", sa.String(40), nullable=False),
        sa.Column("access_token_encrypted", sa.Text(), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "scan_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mining_rules.id"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.Enum("running", "completed", "failed", name="scanstatus"), nullable=False),
        sa.Column("items_found", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_accepted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table("scan_runs")
    op.drop_table("mercado_livre_credentials")
    inspector = sa.inspect(op.get_bind())
    candidate_uniques = {x["name"] for x in inspector.get_unique_constraints("product_candidates")}
    if "uq_candidate_owner_external" in candidate_uniques:
        op.drop_constraint("uq_candidate_owner_external", "product_candidates", type_="unique")
    candidate_columns = {tuple(x["column_names"]) for x in inspector.get_unique_constraints("product_candidates")}
    if ("marketplace", "external_id") not in candidate_columns:
        op.create_unique_constraint("product_candidates_marketplace_external_id_key", "product_candidates", ["marketplace", "external_id"])
    queue_uniques = {x["name"] for x in inspector.get_unique_constraints("publication_queue")}
    if "uq_queue_idempotency" in queue_uniques:
        op.drop_constraint("uq_queue_idempotency", "publication_queue", type_="unique")
    for table, columns in (("publication_queue", ["idempotency_key", "candidate_id", "user_id"]), ("product_candidates", ["last_seen_at", "score_details", "message_text", "source_rule_id"]), ("mining_rules", ["destination_id", "bot_id", "next_run_at"])):
        for column in columns:
            op.drop_column(table, column)
    op.execute("DROP TYPE IF EXISTS scanstatus")
