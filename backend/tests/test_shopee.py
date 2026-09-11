import hashlib
import json
from types import SimpleNamespace

import httpx

from app.services import marketplaces
from app.services.marketplaces import ShopeeProvider


def test_shopee_signature_uses_exact_payload(monkeypatch):
    monkeypatch.setattr(marketplaces.time, "time", lambda: 1_700_000_000)
    payload, authorization = ShopeeProvider.signed_request(
        "123", "secret", "query Test { ok }", {"page": 1}
    )
    expected_payload = b'{"query":"query Test { ok }","variables":{"page":1}}'
    expected = hashlib.sha256(b"1231700000000" + expected_payload + b"secret").hexdigest()
    assert payload == expected_payload
    assert authorization == (
        f"SHA256 Credential=123, Timestamp=1700000000, Signature={expected}"
    )


async def test_shopee_normalizes_affiliate_offer(monkeypatch):
    settings = SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret",
        shopee_api_url="https://example.test/graphql",
    )
    monkeypatch.setattr(marketplaces, "get_settings", lambda: settings)

    def handler(request: httpx.Request):
        assert request.headers["Authorization"].startswith("SHA256 Credential=123")
        body = json.loads(request.content)
        assert body["variables"]["keyword"] == "fone bluetooth"
        assert body["variables"]["listType"] == 0
        assert body["variables"]["sortType"] == 1
        return httpx.Response(200, json={"data": {"productOfferV2": {"nodes": [{
            "itemId": "42", "productName": "Fone Bluetooth",
            "productLink": "https://shopee.com.br/product/1/42",
            "offerLink": "https://s.shopee.com.br/affiliate",
            "imageUrl": "https://example.test/image.jpg", "priceMin": "80.00",
            "priceDiscountRate": 20, "sales": 500, "ratingStar": 4.8,
            "commissionRate": "12.5%", "commission": "10.00",
            "productCatIds": [100535, 100582, 100625],
            "periodStartTime": 1_700_000_000,
        }]}}})

    transport = httpx.MockTransport(handler)
    original_client = httpx.AsyncClient

    class Client:
        def __init__(self, **kwargs):
            self.client = original_client(transport=transport, **kwargs)

        async def __aenter__(self):
            return await self.client.__aenter__()

        async def __aexit__(self, *args):
            return await self.client.__aexit__(*args)

    monkeypatch.setattr(marketplaces.httpx, "AsyncClient", Client)
    products = await ShopeeProvider().search_offers(
        {"required_keywords": ["fone", "bluetooth"], "limit": 20}, ""
    )
    assert len(products) == 1
    assert products[0].external_id == "42"
    assert str(products[0].price) == "80.00"
    assert str(products[0].original_price) == "100.00"
    assert products[0].affiliate_url == "https://s.shopee.com.br/affiliate"
    assert str(products[0].commission_rate) == "12.5"
    assert products[0].category_id == "100625"
    assert products[0].category_ids == ["100535", "100582", "100625"]
    assert products[0].offer_start_at is not None
