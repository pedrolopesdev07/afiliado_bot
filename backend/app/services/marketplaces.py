import hashlib
import json
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from app.core.config import get_settings


class MarketplaceError(Exception):
    pass


@dataclass
class NormalizedProduct:
    marketplace: str
    external_id: str
    title: str
    image_url: str
    product_url: str
    price: Decimal
    original_price: Decimal | None = None
    discount_percentage: int | None = None
    sales_count: int | None = None
    rating: Decimal | None = None
    stock_quantity: int | None = None
    category_id: str | None = None
    category_name: str | None = None
    affiliate_url: str | None = None
    commission_rate: Decimal | None = None
    estimated_commission: Decimal | None = None
    shop_id: str | None = None
    shop_name: str | None = None
    category_ids: list[str] = field(default_factory=list)
    is_key_seller: bool = False
    offer_start_at: datetime | None = None


class MarketplaceProvider(ABC):
    @abstractmethod
    async def search_offers(self, filters: dict, access_token: str) -> list[NormalizedProduct]: ...


class ShopeeProvider(MarketplaceProvider):
    def __init__(self):
        self.warnings = []
        self._keyword_unavailable = False
        self._catalog_pages = {}

    fields = """itemId productName productLink offerLink imageUrl priceMin priceMax
        priceDiscountRate sales ratingStar commissionRate commission shopId shopName
        productCatIds periodStartTime"""
    variable_types = {"keyword": "String", "shopId": "Int64", "itemId": "Int64",
                      "productCatId": "Int", "isKeySeller": "Boolean", "listType": "Int",
                      "sortType": "Int", "page": "Int!", "limit": "Int!"}

    @classmethod
    def search_query(cls, variables):
        # Shopee rejects null optional arguments and expects Int64 variables as strings.
        declarations = ", ".join(f"${key}: {cls.variable_types[key]}" for key in variables)
        arguments = ", ".join(f"{key}: ${key}" for key in variables)
        return (f"query ProductOffers({declarations}) {{ productOfferV2({arguments}) {{ "
                f"nodes {{ {cls.fields} }} pageInfo {{ page limit hasNextPage }} }} }}")

    @staticmethod
    def signed_request(app_id: str, secret: str, query: str, variables: dict) -> tuple[bytes, str]:
        payload = json.dumps(
            {"query": query, "variables": variables},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hashlib.sha256(
            app_id.encode() + timestamp.encode() + payload + secret.encode()
        ).hexdigest()
        authorization = (
            f"SHA256 Credential={app_id}, Timestamp={timestamp}, Signature={signature}"
        )
        return payload, authorization

    async def search_offers(self, filters: dict, access_token: str) -> list[NormalizedProduct]:
        settings = get_settings()
        if not settings.shopee_app_id or not settings.shopee_secret:
            raise MarketplaceError("Configure SHOPEE_APP_ID e SHOPEE_SECRET antes da busca.")
        keywords = filters.get("required_keywords") or []
        variables = {
            "keyword": " ".join(str(value) for value in keywords) or None,
            "shopId": str(int(filters["shop_id"])) if filters.get("shop_id") else None,
            "itemId": str(int(filters["item_id"])) if filters.get("item_id") else None,
            "productCatId": (
                int(filters["product_cat_id"]) if filters.get("product_cat_id") else None
            ),
            "isKeySeller": filters.get("is_key_seller"),
            # 0 = catálogo geral; 1 = relevância. Estes padrões reproduzem a
            # intenção da busca do comprador, em vez de priorizar comissão.
            "listType": int(filters.get("list_type", 0)),
            "sortType": int(filters.get("sort_type", 1)),
            "page": min(max(int(filters.get("page", 1)), 1), 100),
            "limit": min(max(int(filters.get("limit", 50)), 1), 50),
        }
        variables = {key: value for key, value in variables.items() if value is not None}
        keyword = variables.get("keyword")
        if keyword and self._keyword_unavailable:
            variables.pop("keyword")
        result = await self._search_result(settings, variables)
        errors = result.get("errors") or []
        if keyword and "keyword" in variables and errors and all(
            str((error.get("extensions") or {}).get("code")) == "10000" for error in errors
        ):
            # The keyword resolver can fail while the general catalog still works.
            # Keep every other remote constraint and enforce the terms locally.
            variables.pop("keyword")
            result = await self._search_result(settings, variables)
            if not result.get("errors"):
                self._keyword_unavailable = True
                self.warnings.append(
                    "A busca por palavras-chave da Shopee retornou erro 10000. "
                    "Os termos foram aplicados localmente ao catálogo consultado; "
                    "a busca pode retornar menos produtos."
                )
        local_category = None
        if variables.get("productCatId") and result.get("errors") and all(
            str((error.get("extensions") or {}).get("code")) == "10000"
            for error in result["errors"]
        ):
            # Some category resolvers reject listType=0. Try the same category
            # without that optional argument before consulting the broad catalog.
            variables.pop("listType", None)
            result = await self._search_result(settings, variables)
            if result.get("errors") and all(
                str((error.get("extensions") or {}).get("code")) == "10000"
                for error in result["errors"]
            ):
                local_category = str(variables.pop("productCatId"))
                variables["listType"] = int(filters.get("list_type", 0))
                result = await self._search_result(settings, variables)
                self.warnings.append(
                    "A consulta por categoria da Shopee está instável. "
                    "A categoria foi conferida pelos IDs dos produtos no catálogo; "
                    "a busca pode retornar menos produtos."
                )
        if result.get("errors"):
            error = result["errors"][0]
            extension = error.get("extensions") or {}
            code = extension.get("code")
            message = extension.get("message") or error.get("message") or "Erro desconhecido"
            suffix = f" ({code})" if code else ""
            raise MarketplaceError(f"Shopee recusou a consulta{suffix}: {message}")

        nodes = (((result.get("data") or {}).get("productOfferV2") or {}).get("nodes") or [])
        products = self.normalize(nodes, filters)
        local_keyword = keyword if keyword and "keyword" not in variables and not filters.get("catalog_fallback_unfiltered") else None
        if local_category or local_keyword:
            def searchable(value):
                return "".join(char for char in unicodedata.normalize("NFKD", value.casefold())
                               if not unicodedata.combining(char))
            terms = searchable(local_keyword or "").split()
            products = []
            seen = set()
            # A short *filtered* page does not mean the catalog is exhausted.
            # Inspect a bounded 250-item window instead of stopping on zero matches.
            for offset in range(5):
                catalog_variables = {**variables, "limit": 50, "page": variables["page"] + offset}
                if catalog_variables["page"] > 100:
                    break
                catalog = await self._search_result(settings, catalog_variables)
                if catalog.get("errors"):
                    raise MarketplaceError("A Shopee interrompeu a consulta alternativa do catálogo. Tente novamente mais tarde.")
                page = (catalog.get("data") or {}).get("productOfferV2") or {}
                page_nodes = page.get("nodes") or []
                for product in self.normalize(page_nodes, filters):
                    if (product.external_id not in seen
                            and (not local_category or local_category in product.category_ids)
                            and all(term in searchable(product.title) for term in terms)):
                        products.append(product)
                        seen.add(product.external_id)
                if len(products) >= variables["limit"] or not page_nodes or (page.get("pageInfo") or {}).get("hasNextPage") is False:
                    break
            products = products[:variables["limit"]]
        return products

    async def _search_result(self, settings, variables):
        cache_key = json.dumps(variables, sort_keys=True)
        if "keyword" not in variables and cache_key in self._catalog_pages:
            return self._catalog_pages[cache_key]
        payload, authorization = self.signed_request(
            settings.shopee_app_id, settings.shopee_secret, self.search_query(variables), variables
        )
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    settings.shopee_api_url,
                    content=payload,
                    headers={"Content-Type": "application/json", "Authorization": authorization},
                )
                response.raise_for_status()
                result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MarketplaceError("Falha ao consultar a API oficial da Shopee.") from exc
        if "keyword" not in variables and not result.get("errors"):
            self._catalog_pages[cache_key] = result
        return result

    @staticmethod
    def normalize(nodes, filters=None):
        filters = filters or {}
        products = []
        for item in nodes:
            item_id, title = item.get("itemId"), item.get("productName")
            price_value = item.get("priceMin") or item.get("priceMax")
            if not item_id or not title or price_value in (None, ""):
                continue
            price = Decimal(str(price_value))
            discount = int(Decimal(str(item.get("priceDiscountRate") or 0)))
            original = (
                (price / (Decimal(1) - Decimal(discount) / Decimal(100))).quantize(Decimal("0.01"))
                if 0 < discount < 100 else None
            )
            category_ids = [str(value) for value in (item.get("productCatIds") or [])]
            products.append(NormalizedProduct(
                marketplace="shopee", external_id=str(item_id), title=str(title),
                image_url=str(item.get("imageUrl") or ""),
                product_url=str(item.get("productLink") or item.get("offerLink") or ""),
                affiliate_url=str(item.get("offerLink") or "") or None,
                price=price, original_price=original,
                discount_percentage=discount or None,
                sales_count=_int_or_none(item.get("sales")),
                rating=_decimal_or_none(item.get("ratingStar")),
                commission_rate=_rate_or_none(item.get("commissionRate")),
                estimated_commission=_decimal_or_none(item.get("commission")),
                shop_id=str(item.get("shopId")) if item.get("shopId") is not None else None,
                shop_name=str(item.get("shopName") or "") or None,
                category_id=category_ids[-1] if category_ids else None,
                category_ids=category_ids,
                is_key_seller=bool(filters.get("is_key_seller")),
                offer_start_at=_timestamp_or_none(item.get("periodStartTime")),
            ))
        return products

    async def product_details(self, identities):
        """Lookup exact (shop, item) pairs in batches, retaining partial successes."""
        identities = list(dict.fromkeys((str(int(shop)), str(int(item))) for shop, item in identities))
        found, failures = {}, {}
        if not identities:
            return found, failures
        settings = get_settings()
        if not settings.shopee_app_id or not settings.shopee_secret:
            return found, dict.fromkeys(identities, "API Shopee não configurada.")
        deadline = time.monotonic() + 60
        async with httpx.AsyncClient(timeout=15) as client:
            for offset in range(0, len(identities), 10):
                batch = identities[offset:offset + 10]
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    failures.update(dict.fromkeys(identities[offset:], "Tempo de consulta excedido. Tente completar os dados novamente."))
                    break
                # Numeric literals are validated above; no file text is interpolated.
                query = "{ " + " ".join(
                    f"p{i}: productOfferV2(shopId: {shop}, itemId: {item}, page: 1, limit: 1) "
                    f"{{ nodes {{ {self.fields} }} }}" for i, (shop, item) in enumerate(batch)
                ) + " }"
                payload, authorization = self.signed_request(settings.shopee_app_id, settings.shopee_secret, query, {})
                try:
                    response = await client.post(settings.shopee_api_url, content=payload,
                        headers={"Content-Type": "application/json", "Authorization": authorization},
                        timeout=min(15, remaining))
                    response.raise_for_status()
                    result = response.json()
                    if result.get("errors") and not result.get("data"):
                        failures.update(dict.fromkeys(identities[offset:], "Shopee recusou a consulta. Tente novamente mais tarde."))
                        break
                except (httpx.HTTPError, ValueError):
                    failures.update(dict.fromkeys(identities[offset:], "API Shopee indisponível. Tente novamente mais tarde."))
                    break
                for i, identity in enumerate(batch):
                    nodes = ((result.get("data") or {}).get(f"p{i}") or {}).get("nodes") or []
                    try:
                        matches = [p for p in self.normalize(nodes)
                                   if (p.shop_id, p.external_id) == identity]
                    except (ValueError, ArithmeticError, TypeError):
                        matches = []
                    if matches:
                        found[identity] = matches[0]
                    else:
                        failures[identity] = "Produto não retornado pela API Shopee. Dados do CSV preservados."
        return found, failures


def _decimal_or_none(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace("%", "").replace(",", "."))
    except (ArithmeticError, ValueError):
        return None


def _rate_or_none(value) -> Decimal | None:
    rate = _decimal_or_none(value)
    if rate is not None and abs(rate) <= 1:
        return rate * Decimal(100)
    return rate


def _int_or_none(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _timestamp_or_none(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC) if value not in (None, "") else None
    except (TypeError, ValueError, OSError):
        return None


def provider_for(marketplace: str) -> MarketplaceProvider:
    if marketplace == "shopee":
        return ShopeeProvider()
    raise MarketplaceError("Marketplace não suportado.")
