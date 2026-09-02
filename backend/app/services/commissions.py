import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import CommissionRate

CATEGORIES = [
    "Casa, Móveis e Decoração", "Acessórios para Veículos", "Informática",
    "Celulares e Telefones", "Bebês", "Arte, Papelaria e Armarinho",
    "Instrumentos Musicais", "Games", "Calçados, Roupas e Bolsas",
    "Beleza e Cuidado Pessoal", "Ferramentas", "Agro", "Joias e Relógios",
    "Antiguidades e Coleções", "Ingressos", "Esportes e Fitness",
    "Brinquedos e Hobbies", "Construção", "Eletrônicos, Áudio e Vídeo",
    "Pet Shop", "Câmeras e Acessórios", "Eletrodomésticos", "Saúde",
    "Indústria e Comércio", "Festas e Lembrancinhas", "Livros, Revistas e Comics",
    "Alimentos e Bebidas",
]

KEYWORDS = {
    "Celulares e Telefones": ("celular", "smartphone", "iphone", "telefone"),
    "Informática": ("notebook", "computador", "monitor", "teclado", "mouse", "ssd", "memória ram"),
    "Eletrônicos, Áudio e Vídeo": ("fone", "bluetooth", "televisão", "smart tv", "caixa de som", "soundbar"),
    "Eletrodomésticos": ("geladeira", "air fryer", "micro-ondas", "liquidificador", "cafeteira", "aspirador"),
    "Beleza e Cuidado Pessoal": ("perfume", "maquiagem", "shampoo", "hidratante", "barbeador"),
    "Calçados, Roupas e Bolsas": ("tênis", "camiseta", "vestido", "calça", "bolsa", "sapato"),
    "Esportes e Fitness": ("academia", "fitness", "bicicleta", "halter", "suplemento esportivo"),
    "Casa, Móveis e Decoração": ("sofá", "mesa", "cadeira", "colchão", "armário", "decoração"),
    "Ferramentas": ("furadeira", "parafusadeira", "serra", "ferramenta"),
    "Games": ("playstation", "xbox", "nintendo", "videogame", "controle gamer"),
    "Pet Shop": ("ração", "pet", "cachorro", "gato"),
    "Alimentos e Bebidas": ("alimento", "bebida", "café", "chocolate", "cerveja"),
}


def _key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return re.sub(r"\s+", " ", "".join(x for x in normalized if not unicodedata.combining(x))).strip()


def categorize(title: str, marketplace_category: str | None = None) -> str:
    if marketplace_category:
        incoming = _key(marketplace_category)
        for category in CATEGORIES:
            if _key(category) == incoming:
                return category
    title_key = _key(title)
    for category, words in KEYWORDS.items():
        if any(_key(word) in title_key for word in words):
            return category
    return "Mais Categorias"


@dataclass
class CommissionEstimate:
    category: str
    direct_rate: Decimal
    indirect_rate: Decimal
    coupon_rate: Decimal
    direct_value: Decimal
    indirect_value: Decimal
    coupon_value: Decimal


def commission_values(
    price: Decimal, direct_rate: Decimal, indirect_rate: Decimal, coupon_rate: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    def money(rate: Decimal) -> Decimal:
        return (price * rate / Decimal(100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    return money(direct_rate), money(indirect_rate), money(coupon_rate)


async def estimate_commission(
    session: AsyncSession, price: Decimal, title: str, marketplace_category: str | None = None
) -> CommissionEstimate:
    category = categorize(title, marketplace_category)
    now = datetime.now(UTC)
    rates = (await session.scalars(select(CommissionRate).where(
        CommissionRate.marketplace == "mercado_livre",
        CommissionRate.affiliate_profile == "generalist", CommissionRate.active.is_(True),
        CommissionRate.category_name.in_([category, "Mais Categorias"]),
        CommissionRate.effective_from <= now,
        or_(CommissionRate.effective_until.is_(None), CommissionRate.effective_until > now),
    ).order_by((CommissionRate.category_name == category).desc(), CommissionRate.effective_from.desc()))).first()
    if not rates:
        raise RuntimeError("Tabela de comissões do Mercado Livre não configurada.")
    direct, indirect, coupon = commission_values(
        price, rates.direct_rate, rates.indirect_rate, rates.coupon_rate
    )
    return CommissionEstimate(category, rates.direct_rate, rates.indirect_rate, rates.coupon_rate,
        direct, indirect, coupon)
