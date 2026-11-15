import hashlib
import json
import re
from types import SimpleNamespace

import httpx
import pytest

from app.services import marketplaces
from app.services.marketplaces import ShopeeProvider


async def test_category_failure_filters_catalog_by_id_and_keeps_user_keywords(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    calls = []
    async def result(settings, variables):
        calls.append(dict(variables))
        if "productCatId" in variables or "keyword" in variables:
            return {"errors": [{"extensions": {"code": 10000}}]}
        return {"data": {"productOfferV2": {"nodes": [
            {"itemId": "1", "productName": "Capa de celular", "priceMin": "10", "productCatIds": [100013]},
            {"itemId": "2", "productName": "Fone Bluetooth", "priceMin": "20", "productCatIds": [100535]},
            {"itemId": "3", "productName": "Fone celular", "priceMin": "30", "productCatIds": [100013]},
        ], "pageInfo": {"hasNextPage": False}}}}
    provider = ShopeeProvider()
    monkeypatch.setattr(provider, "_search_result", result)
    products = await provider.search_offers({"product_cat_id": 100013, "required_keywords": ["fone"]}, "")
    assert [p.external_id for p in products] == ["3"]
    assert any("productCatId" in v and "listType" not in v for v in calls)
    assert provider.warnings


async def test_category_retry_keeps_remote_category_when_only_list_type_fails(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    async def result(settings, variables):
        assert variables["productCatId"] == 100630
        if "listType" in variables:
            return {"errors": [{"extensions": {"code": 10000}}]}
        return {"data": {"productOfferV2": {"nodes": [
            {"itemId": "1", "productName": "Perfume", "priceMin": "10", "productCatIds": [100630]},
        ]}}}
    provider = ShopeeProvider()
    monkeypatch.setattr(provider, "_search_result", result)
    assert len(await provider.search_offers({"product_cat_id": 100630}, "")) == 1


def test_category_catalog_resolves_missing_affiliate_ids_without_title_search():
    from app.services.shopee_categories import category_id
    assert category_id(SimpleNamespace(slug="celulares-e-dispositivos", external_id=None)) == "100013"
    assert category_id(SimpleNamespace(slug="beleza", external_id=None)) == "100630"
    assert category_id(SimpleNamespace(slug="beleza", external_id="custom")) == "custom"


async def test_keyword_system_error_falls_back_without_dropping_other_filters(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    calls = []
    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if "keyword" in body["variables"]:
            return httpx.Response(200, json={"errors": [{"extensions": {"code": 10000, "message": "System Error"}}]})
        return httpx.Response(200, json={"data": {"productOfferV2": {"nodes": [
            {"itemId": "1", "productName": "Fóne Bluetooth", "priceMin": "10", "offerLink": "https://shope.ee/affiliate"},
            {"itemId": "2", "productName": "Capa de celular", "priceMin": "20"},
        ], "pageInfo": {"hasNextPage": False}}}})
    original = httpx.AsyncClient
    monkeypatch.setattr(marketplaces.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    provider = ShopeeProvider()
    filters = {"required_keywords": ["fone", "bluetooth"], "shop_id": 123, "product_cat_id": 456,
               "is_key_seller": True, "sort_type": 2, "page": 3, "limit": 20}
    products = await provider.search_offers(filters, "")
    assert [p.external_id for p in products] == ["1"]
    assert products[0].affiliate_url == "https://shope.ee/affiliate"
    assert calls[1]["variables"] == {k: v for k, v in calls[0]["variables"].items() if k != "keyword"}
    assert len(provider.warnings) == 1
    assert await provider.search_offers({**filters, "required_keywords": ["inexistente"]}, "") == []
    assert len(calls) == 3  # Reuse the expanded catalog page without retrying keyword search.


async def test_local_keyword_search_continues_past_a_page_with_zero_matches(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    pages = []
    async def result(settings, variables):
        if "keyword" in variables:
            return {"errors": [{"extensions": {"code": 10000}}]}
        pages.append(variables["page"])
        title = "Capa de celular" if variables["page"] == 1 else "Fone Bluetooth"
        return {"data": {"productOfferV2": {"nodes": [{"itemId": str(variables["page"]),
            "productName": title, "priceMin": "20"}], "pageInfo": {"hasNextPage": True}}}}
    provider = ShopeeProvider()
    monkeypatch.setattr(provider, "_search_result", result)
    products = await provider.search_offers({"required_keywords": ["fone"], "limit": 1}, "")
    assert [p.title for p in products] == ["Fone Bluetooth"]
    assert 2 in pages


async def test_rotation_terms_can_fall_back_to_general_catalog(monkeypatch):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    async def result(settings, variables):
        if "keyword" in variables:
            return {"errors": [{"extensions": {"code": 10000}}]}
        return {"data": {"productOfferV2": {"nodes": [{"itemId": "1", "productName": "Notebook",
            "priceMin": "2000"}]}}}
    provider = ShopeeProvider()
    monkeypatch.setattr(provider, "_search_result", result)
    products = await provider.search_offers({"required_keywords": ["iphone"], "catalog_fallback_unfiltered": True}, "")
    assert [p.title for p in products] == ["Notebook"]


@pytest.mark.parametrize("code,expected_calls", [(10020, 1), (10000, 2)])
async def test_shopee_fallback_keeps_auth_and_catalog_failures_visible(monkeypatch, code, expected_calls):
    monkeypatch.setattr(marketplaces, "get_settings", lambda: SimpleNamespace(
        shopee_app_id="123", shopee_secret="secret", shopee_api_url="https://example.test/graphql"))
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"errors": [{"extensions": {"code": code, "message": "Refused"}}]})
    original = httpx.AsyncClient
    monkeypatch.setattr(marketplaces.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    provider = ShopeeProvider()
    with pytest.raises(marketplaces.MarketplaceError, match=str(code)):
        await provider.search_offers({"required_keywords": ["fone"]}, "")
    assert len(calls) == expected_calls
    assert provider.warnings == []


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
