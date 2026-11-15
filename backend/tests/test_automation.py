from decimal import Decimal
from types import SimpleNamespace

from app.services.automation import diverse_search_keywords, is_accessory, score_product
from app.services.marketplaces import NormalizedProduct


def product(**overrides):
    values = {
        "marketplace": "mercado_livre",
        "external_id": "MLB123",
        "title": "Fone Bluetooth com desconto",
        "image_url": "https://example.com/image.jpg",
        "product_url": "https://produto.mercadolivre.com.br/MLB123",
        "price": Decimal("70"),
        "original_price": Decimal("100"),
        "discount_percentage": 30,
        "sales_count": 200,
    }
    values.update(overrides)
    return NormalizedProduct(**values)


def rule(**overrides):
    values = {
        "required_keywords": ["fone"],
        "blocked_keywords": ["usado"],
        "minimum_discount": 20,
        "minimum_price": None,
        "maximum_price": None,
        "minimum_sales": 0,
        "categories": [],
        "store": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_score_accepts_matching_offer():
    score, details, accepted = score_product(product(), rule())
    assert accepted is True
    assert score == 30
    assert details["blocked_keywords"] == []


def test_score_rejects_blocked_or_missing_keyword():
    assert score_product(product(title="Fone usado"), rule())[2] is False
    assert score_product(product(title="Notebook novo"), rule())[2] is False


def test_main_product_ranks_above_high_commission_accessory():
    search_rule = rule(required_keywords=["iphone 17"], search_term="iphone 17")
    phone = product(
        title="Apple iPhone 17 256GB", price=Decimal("7000"),
        commission_rate=Decimal("10"), sales_count=1000, rating=Decimal("4.9"),
        is_key_seller=True,
    )
    accessory = product(
        title="Película para iPhone 17", price=Decimal("15"),
        commission_rate=Decimal("50"), sales_count=1000, rating=Decimal("4.9"),
    )
    assert score_product(phone, search_rule)[0] > score_product(accessory, search_rule)[0]


def test_automatic_shopee_search_rotates_multiple_product_types_per_run():
    first = diverse_search_keywords(1, 100)
    next_run = diverse_search_keywords(2, 100)
    assert len(first) == 5
    assert len({keyword[0] for keyword in first}) == 5
    assert first[0] != next_run[0]
    assert len(diverse_search_keywords(1, 2)) == 2


def test_main_product_search_filters_accessories_but_allows_accessory_intent():
    case = product(title="Capinha transparente para iPhone 17")
    assert is_accessory(case, "iphone 17") is True
    assert score_product(
        case,
        rule(required_keywords=["iphone 17"], search_term="iphone 17", only_main_product=True),
    )[2] is False
    assert is_accessory(case, "capinha iphone 17") is False


def test_score_applies_price_sales_rating_category_and_store_filters():
    filtered_rule = rule(
        minimum_price=Decimal("50"), maximum_price=Decimal("100"), minimum_sales=150,
        minimum_rating=Decimal("4.5"), categories=["eletrônicos"], store="Loja Top",
    )
    matching = product(
        rating=Decimal("4.8"), category_name="Eletrônicos",
        shop_id="123", shop_name="Loja Top Oficial",
    )
    assert score_product(matching, filtered_rule)[2] is True
    assert score_product(matching, rule(store="outra loja"))[2] is False

