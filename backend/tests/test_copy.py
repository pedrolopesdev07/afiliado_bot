from decimal import Decimal
from types import SimpleNamespace

from app.services.copy import CategoryDetector, CopyGenerator, DiscountTier, brl, discount_tier


def test_category_detector():
    assert CategoryDetector().detect("Air Fryer Mondial") == "air_fryer"


def test_discount_tiers():
    assert discount_tier(5) == DiscountTier.LOW
    assert discount_tier(25) == DiscountTier.GOOD
    assert discount_tier(40) == DiscountTier.HIGH


def test_brl():
    assert brl(Decimal("4299.00")) == "R$ 4.299,00"


def test_generator_omits_missing_fields():
    p = SimpleNamespace(
        title="Produto",
        category=None,
        price=Decimal("20"),
        original_price=None,
        discount_percentage=None,
        installments=None,
        installment_value=None,
        product_url="https://example.com",
    )
    text = CopyGenerator().generate(p, None)
    assert "De:" not in text and "% OFF" not in text and "https://example.com" in text
