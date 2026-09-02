from decimal import Decimal

from app.services.commissions import categorize, commission_values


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
