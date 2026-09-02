"""versioned affiliate commission rates and estimate snapshots"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0004"
down_revision = "0003"

RATES = {
    "Beleza e Cuidado Pessoal": (16, 8, 3),
    "Calçados, Roupas e Bolsas": (16, 8, 5),
    "Esportes e Fitness": (16, 8, 5),
    "Acessórios para Veículos": (12, 6, 3),
    "Bebês": (12, 6, 3),
    "Brinquedos e Hobbies": (12, 6, 3),
    "Casa, Móveis e Decoração": (12, 6, 3),
    "Construção": (12, 6, 3),
    "Ferramentas": (12, 6, 3),
    "Games": (12, 6, 3),
    "Joias e Relógios": (12, 6, 3),
    "Livros, Revistas e Comics": (12, 6, 3),
    "Câmeras e Acessórios": (5, Decimal("2.5"), 3),
    "Celulares e Telefones": (5, Decimal("2.5"), 3),
    "Eletrodomésticos": (5, Decimal("2.5"), 3),
    "Eletrônicos, Áudio e Vídeo": (5, Decimal("2.5"), 3),
    "Informática": (5, Decimal("2.5"), 3),
    "Alimentos e Bebidas": (0, 0, 3),
    "Mais Categorias": (12, 6, 3),
}


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "commission_rates" not in inspector.get_table_names():
        op.create_table(
        "commission_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("marketplace", sa.String(50), nullable=False),
        sa.Column("affiliate_profile", sa.String(50), nullable=False),
        sa.Column("category_name", sa.String(150), nullable=False),
        sa.Column("direct_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("indirect_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("coupon_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_until", sa.DateTime(timezone=True)),
        sa.Column("source_url", sa.Text()),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("marketplace", "affiliate_profile", "category_name", "effective_from"),
    )
    candidate_columns = [
        sa.Column("marketplace_category_id", sa.String(100)), sa.Column("category_name", sa.String(150)),
        sa.Column("direct_commission_rate", sa.Numeric(5, 2)), sa.Column("indirect_commission_rate", sa.Numeric(5, 2)),
        sa.Column("coupon_commission_rate", sa.Numeric(5, 2)), sa.Column("estimated_direct_commission", sa.Numeric(12, 2)),
        sa.Column("estimated_indirect_commission", sa.Numeric(12, 2)), sa.Column("estimated_coupon_commission", sa.Numeric(12, 2)),
    ]
    offer_columns = [sa.Column("commission_category", sa.String(150)),
        sa.Column("estimated_direct_commission", sa.Numeric(12, 2)), sa.Column("estimated_indirect_commission", sa.Numeric(12, 2)),
        sa.Column("estimated_coupon_commission", sa.Numeric(12, 2))]
    existing_candidates = {x["name"] for x in inspector.get_columns("product_candidates")}
    existing_offers = {x["name"] for x in inspector.get_columns("offers")}
    for column in candidate_columns:
        if column.name not in existing_candidates:
            op.add_column("product_candidates", column)
    for column in offer_columns:
        if column.name not in existing_offers:
            op.add_column("offers", column)
    table = sa.table("commission_rates", sa.column("id"), sa.column("marketplace"),
        sa.column("affiliate_profile"), sa.column("category_name"), sa.column("direct_rate"),
        sa.column("indirect_rate"), sa.column("coupon_rate"), sa.column("effective_from"),
        sa.column("source_url"), sa.column("active"))
    effective = datetime(2026, 8, 30, tzinfo=UTC)
    rows = [
        {
            "id": uuid.uuid4(),
            "marketplace": "mercado_livre",
            "affiliate_profile": "generalist",
            "category_name": category,
            "direct_rate": direct,
            "indirect_rate": indirect,
            "coupon_rate": coupon,
            "effective_from": effective,
            "source_url": "https://www.mercadolivre.com.br/ajuda/30228",
            "active": True,
        }
        for category, (direct, indirect, coupon) in RATES.items()
    ]
    statement = postgresql.insert(table).values(rows)
    statement = statement.on_conflict_do_update(
        index_elements=["marketplace", "affiliate_profile", "category_name", "effective_from"],
        set_={
            "direct_rate": statement.excluded.direct_rate,
            "indirect_rate": statement.excluded.indirect_rate,
            "coupon_rate": statement.excluded.coupon_rate,
            "source_url": statement.excluded.source_url,
            "active": statement.excluded.active,
        },
    )
    op.execute(statement)


def downgrade():
    for column in ("estimated_coupon_commission", "estimated_indirect_commission", "estimated_direct_commission", "commission_category"):
        op.drop_column("offers", column)
    for column in ("estimated_coupon_commission", "estimated_indirect_commission", "estimated_direct_commission", "coupon_commission_rate", "indirect_commission_rate", "direct_commission_rate", "category_name", "marketplace_category_id"):
        op.drop_column("product_candidates", column)
    op.drop_table("commission_rates")
