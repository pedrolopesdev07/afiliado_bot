from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from app.services.automation import score_product
from app.services.marketplaces import NormalizedProduct
from app.services.mercado_livre_auth import authorization_url, validate_state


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
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_score_accepts_matching_offer():
    score, details, accepted = score_product(product(), rule())
    assert accepted is True
    assert score == 75
    assert details["blocked_keywords"] == []


def test_score_rejects_blocked_or_missing_keyword():
    assert score_product(product(title="Fone usado"), rule())[2] is False
    assert score_product(product(title="Notebook novo"), rule())[2] is False


def test_oauth_state_is_signed(monkeypatch):
    from app.core import config

    config.get_settings.cache_clear()
    monkeypatch.setenv("MERCADO_LIVRE_CLIENT_ID", "123")
    monkeypatch.setenv("MERCADO_LIVRE_CLIENT_SECRET", "secret")
    user_id = str(uuid4())
    url = authorization_url(user_id)
    state = url.split("state=", 1)[1]
    assert validate_state(state) == user_id
    config.get_settings.cache_clear()
