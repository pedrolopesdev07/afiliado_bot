import random
import re
from decimal import Decimal
from enum import StrEnum


class DiscountTier(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    GOOD = "good"
    HIGH = "high"


def discount_tier(value: int | None) -> DiscountTier:
    value = value or 0
    return (
        DiscountTier.LOW
        if value < 10
        else DiscountTier.NORMAL
        if value < 20
        else DiscountTier.GOOD
        if value < 40
        else DiscountTier.HIGH
    )


class CategoryDetector:
    keywords = {
        "air_fryer": ["air fryer", "fritadeira"],
        "smartphones": ["smartphone", "celular", "iphone", "galaxy", "redmi", "motorola"],
        "informatica": ["notebook", "computador", "ssd", "monitor"],
        "tv": ["smart tv", "televisão"],
        "fones": ["fone", "headset", "earbuds"],
        "tenis": ["tênis", "tenis"],
        "perfume": ["perfume", "colônia"],
        "games": ["playstation", "xbox", "nintendo", "game"],
    }

    def detect(self, title: str, category: str | None = None) -> str:
        value = f"{title} {category or ''}".lower()
        return next(
            (name for name, words in self.keywords.items() if any(word in value for word in words)),
            category or "generic",
        )


PHRASES = {
    "generic": [
        "👀 Essa oferta merece uma olhada",
        "🔥 Preço bom passando na sua tela",
        "🤯 Achado do dia liberado",
    ],
    "air_fryer": [
        "👀 O óleo de cozinha acabou de ficar preocupado",
        "🍟 A batata frita ficou feliz com esse preço",
    ],
    "smartphones": [
        "📱 Seu celular antigo fingindo que não viu essa oferta",
        "👀 Talvez tenha chegado a hora de aposentar o guerreiro",
    ],
    "tenis": ["👟 Seu tênis velho já entendeu o recado"],
    "perfume": ["✨ Cheiro de rico, preço nem tanto"],
}


def brl(value: Decimal) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


SHEIN_PRICE_HOOK = "🔥 OLHA ESSE PREÇO!"
SHEIN_COMBO_HOOK = "👗 Vale combinar com outras peças e conferir os cupons disponíveis para montar seu combo de descontos!"


def shein_promotion_copy(text: str, discount: int | None) -> str:
    if discount == 0:
        # Do not match the zero in 10%, 20% or a nonzero decimal percentage.
        parts = re.split(r"(https?://\S+)", text)
        text = "".join(
            part if index % 2 else re.sub(
                r"(?<![\d.,])0(?:[.,]0+)?\s*%[ \t]*(?:OFF\b)?",
                SHEIN_PRICE_HOOK, part, flags=re.IGNORECASE,
            )
            for index, part in enumerate(parts)
        )
        if SHEIN_PRICE_HOOK not in text:
            text = f"{SHEIN_PRICE_HOOK}\n\n{text}"
    elif discount is not None and 1 <= discount <= 9 and SHEIN_COMBO_HOOK not in text:
        text = f"{SHEIN_COMBO_HOOK}\n\n{text}"
    return text


class CopyGenerator:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.detector = CategoryDetector()

    def generate(self, product, affiliate_url: str | None, coupon: str | None = None) -> str:
        category = self.detector.detect(product.title, product.category)
        choices = PHRASES.get(category, PHRASES["generic"])
        lines = [self.rng.choice(choices), "", f"🔥 {product.title}", ""]
        if product.original_price is not None:
            lines.append(f"De: {brl(product.original_price)}")
        lines.append(f"Por: {brl(product.price)}")
        if product.discount_percentage is not None and product.discount_percentage > 0:
            lines += ["", f"💸 {product.discount_percentage}% OFF"]
        if product.installments and product.installment_value:
            lines.append(f"Em {product.installments}x de {brl(product.installment_value)}")
        if coupon:
            lines += ["", f"🎟️ Cupom: {coupon}"]
        lines += [
            "",
            "⚠️ preço pode mudar a qualquer momento",
            "",
            "🛒 PEGAR OFERTA:",
            affiliate_url or product.product_url,
        ]
        text = "\n".join(lines)
        if getattr(product, "marketplace", None) == "shein":
            text = shein_promotion_copy(text, product.discount_percentage)
        return text
