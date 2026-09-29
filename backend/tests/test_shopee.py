import hashlib
import json
import re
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
        assert "shopId" not in body["variables"]
        assert "$shopId" not in body["query"]
        assert all(value is not None for value in body["variables"].values())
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


async def test_search_encodes_int64_as_strings_and_omits_nulls(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    def handler(request):
        body = json.loads(request.content)
        assert body["variables"]["itemId"] == "22892833180"
        assert body["variables"]["shopId"] == "832036467"
        assert "keyword" not in body["variables"] and "$keyword" not in body["query"]
        assert body["variables"]["isKeySeller"] is False
        return httpx.Response(200, json={"data": {"productOfferV2": {"nodes": []}}})
    original = httpx.AsyncClient
    monkeypatch.setattr(marketplaces.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    assert await ShopeeProvider().search_offers(
        {"shop_id": 832036467, "item_id": 22892833180, "is_key_seller": False}, "") == []


async def test_batch_matches_exact_ids_keeps_partial_results_and_stops_on_rate_limit(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    calls = []
    def handler(request):
        calls.append(request)
        if len(calls) == 2:
            return httpx.Response(429)
        query = json.loads(request.content)["query"]
        matches = re.findall(r"(p\d+): productOfferV2\(shopId: (\d+), itemId: (\d+)", query)
        assert len(matches) == 10
        return httpx.Response(200, json={"data": {alias: {"nodes": [{
            "itemId": item, "shopId": shop if item != "2" else "999",
            "productName": "Produto", "priceMin": "10", "imageUrl": "https://example.test/p.jpg",
        }]} for alias, shop, item in matches}})
    original = httpx.AsyncClient
    monkeypatch.setattr(marketplaces.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    found, failures = await ShopeeProvider().product_details([("1", str(i)) for i in range(1, 26)])
    assert len(calls) == 2 and len(found) == 9 and len(failures) == 16
    assert ("1", "2") not in found and ("1", "2") in failures
