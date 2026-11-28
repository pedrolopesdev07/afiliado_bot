from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.copy import (
    SHEIN_COMBO_HOOK,
    SHEIN_PRICE_HOOK,
    CategoryDetector,
    CopyGenerator,
    DiscountTier,
    brl,
    discount_tier,
    shein_promotion_copy,
)


@pytest.mark.parametrize("discount", [0, 1, 9, 10, 50])
def test_shein_promotion_hooks_and_idempotency(discount):
    link = "https://onelink.shein.com/example"
    text = f"Blusa\n{discount}% OFF\nR$ 50,00\n{link}"
    result = shein_promotion_copy(text, discount)
    assert link in result and "R$ 50,00" in result
    assert (SHEIN_PRICE_HOOK in result) == (discount == 0)
    assert (SHEIN_COMBO_HOOK in result) == (1 <= discount <= 9)
    if discount:
        assert f"{discount}% OFF" in result
    else:
        assert "0%" not in result
    assert shein_promotion_copy(result, discount) == result


def test_zero_discount_does_not_change_other_percentages_or_claim_deadline():
    text = shein_promotion_copy("0% OFF, cupom 10% e comissão 0,5% https://onelink.shein.com/a0%20b", 0)
    assert "10%" in text and "0,5%" in text
    assert "https://onelink.shein.com/a0%20b" in text
    assert "SÓ HOJE" not in text


def test_shein_generated_copy_uses_discount_hook():
    product = SimpleNamespace(marketplace="shein", title="Blusa", category=None,
        price=Decimal("50"), original_price=None, discount_percentage=0,
        installments=None, installment_value=None, product_url="https://br.shein.com/product-p-1.html")
    result = CopyGenerator().generate(product, None)
    assert "0%" not in result and SHEIN_PRICE_HOOK in result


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
