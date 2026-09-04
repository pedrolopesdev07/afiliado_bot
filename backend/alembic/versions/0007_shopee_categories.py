"""add the Shopee category catalog"""

import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0007"
down_revision = "0006"

CATEGORIES = (
    ("acessorios-de-moda", "Acessórios de Moda"),
    ("acessorios-para-veiculos", "Acessórios para Veículos"),
    ("alimentos-e-bebidas", "Alimentos e Bebidas"),
    ("animais-domesticos", "Animais Domésticos"),
    ("automoveis", "Automóveis"),
    ("beleza", "Beleza"),
    ("bolsas-femininas", "Bolsas Femininas"),
    ("bolsas-masculinas", "Bolsas Masculinas"),
    ("brinquedos-e-hobbies", "Brinquedos e Hobbies"),
    ("casa-e-construcao", "Casa e Construção"),
    ("celulares-e-dispositivos", "Celulares e Dispositivos"),
    ("computadores-e-acessorios", "Computadores e Acessórios"),
    ("cameras-e-drones", "Câmeras e Drones"),
    ("eletrodomesticos", "Eletrodomésticos"),
    ("esportes-e-lazer", "Esportes e Lazer"),
    ("jogos-e-consoles", "Jogos e Consoles"),
    ("livros-e-revistas", "Livros e Revistas"),
    ("moda-infantil", "Moda Infantil"),
    ("motocicletas", "Motocicletas"),
    ("mae-e-bebe", "Mãe e Bebê"),
    ("papelaria", "Papelaria"),
    ("relogios", "Relógios"),
    ("roupas-femininas", "Roupas Femininas"),
    ("roupas-masculinas", "Roupas Masculinas"),
    ("roupas-plus-size", "Roupas Plus Size"),
    ("sapatos-femininos", "Sapatos Femininos"),
    ("sapatos-masculinos", "Sapatos Masculinos"),
    ("saude", "Saúde"),
    ("shopee-doacoes", "Shopee Doações"),
    ("viagens-e-bagagens", "Viagens e Bagagens"),
    ("audio", "Áudio"),
)


def upgrade():
    op.create_table(
        "marketplace_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("marketplace", sa.String(50), nullable=False),
        sa.Column("external_id", sa.String(100)),
        sa.Column("slug", sa.String(120), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("marketplace", "slug"),
    )
    op.create_index(
        "ix_marketplace_categories_marketplace", "marketplace_categories", ["marketplace"]
    )
    table = sa.table(
        "marketplace_categories",
        sa.column("id"), sa.column("marketplace"), sa.column("external_id"),
        sa.column("slug"), sa.column("name"), sa.column("active"), sa.column("sort_order"),
    )
    op.bulk_insert(table, [
        {
            "id": uuid.uuid5(uuid.NAMESPACE_URL, f"ofertabot:shopee:{slug}"),
            "marketplace": "shopee", "external_id": None, "slug": slug,
            "name": name, "active": True, "sort_order": position,
        }
        for position, (slug, name) in enumerate(CATEGORIES, start=1)
    ])


def downgrade():
    op.drop_index("ix_marketplace_categories_marketplace", table_name="marketplace_categories")
    op.drop_table("marketplace_categories")
