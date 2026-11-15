import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.db.base import Offer, Product
from app.services.commissions import apply_offer_commission, categorize, commission_values


def test_uses_marketplace_category_when_available():
    assert categorize("Produto genérico", "Informática") == "Informática"


def test_categorizes_title_and_falls_back():
    assert categorize("Notebook gamer 16 GB") == "Informática"
    assert categorize("Perfume feminino 100 ml") == "Beleza e Cuidado Pessoal"
    assert categorize("Produto sem palavras conhecidas") == "Mais Categorias"


def test_calculates_money_with_decimal_rounding():
    assert commission_values(
        Decimal("99.90"), Decimal("16"), Decimal("8"), Decimal("3")
    ) == (Decimal("15.98"), Decimal("7.99"), Decimal("3.00"))


def test_applies_direct_commission_to_mercado_livre_offer():
    offer = Offer(price_snapshot=Decimal("100"))
    product = Product(marketplace="mercado_livre", title="Notebook", category=None)
    estimate = SimpleNamespace(
        category="Informática",
        direct_value=Decimal("5.00"),
        indirect_value=Decimal("2.50"),
        coupon_value=Decimal("3.00"),
    )
    with patch(
        "app.services.commissions.estimate_commission",
        new=AsyncMock(return_value=estimate),
    ) as estimate_commission:
        asyncio.run(apply_offer_commission(AsyncMock(), offer, product))

    estimate_commission.assert_awaited_once()
    assert offer.commission_category == "Informática"
    assert offer.estimated_direct_commission == Decimal("5.00")
    assert offer.estimated_indirect_commission == Decimal("2.50")
    assert offer.estimated_coupon_commission == Decimal("3.00")


def test_skips_commission_estimate_for_other_marketplaces():
    offer = Offer(price_snapshot=Decimal("100"))
    product = Product(marketplace="shopee", title="Notebook", category=None)
    with patch("app.services.commissions.estimate_commission", new=AsyncMock()) as estimate:
        asyncio.run(apply_offer_commission(AsyncMock(), offer, product))

    estimate.assert_not_awaited()
