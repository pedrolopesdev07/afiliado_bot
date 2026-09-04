import asyncio
import hashlib
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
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


class MarketplaceProvider(ABC):
    @abstractmethod
    async def search_offers(self, filters: dict, access_token: str) -> list[NormalizedProduct]: ...


class MercadoLivreProvider(MarketplaceProvider):
    """Read-only client for the documented Mercado Livre API."""

    api_url = "https://api.mercadolibre.com"

    async def search_offers(self, filters: dict, access_token: str) -> list[NormalizedProduct]:
        page = max(int(filters.get("page", 1)), 1)
        page_limit = min(int(filters.get("limit", 50)), 50)
        params: dict[str, str | int] = {"limit": page_limit, "offset": (page - 1) * page_limit}
        categories = filters.get("categories") or []
        keywords = filters.get("required_keywords") or []
        if categories:
            params["category"] = categories[0]
        if keywords:
            params["q"] = " ".join(keywords)
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get(
                    f"{self.api_url}/sites/MLB/search", params=params, headers=headers
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MarketplaceError("Falha ao consultar a API oficial do Mercado Livre.") from exc

        category_ids = {str(x["category_id"]) for x in payload.get("results", []) if x.get("category_id")}
        async def category_name(category_id: str) -> tuple[str, str | None]:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    result = await client.get(f"{self.api_url}/categories/{category_id}", headers=headers)
                    result.raise_for_status()
                    return category_id, result.json().get("name")
            except (httpx.HTTPError, ValueError):
                return category_id, None
        category_names = dict(await asyncio.gather(*(category_name(x) for x in category_ids)))

        products = []
        for item in payload.get("results", []):
            price = item.get("price")
            if not item.get("id") or not item.get("title") or price is None:
                continue
            original = item.get("original_price")
            discount = (
                int(((Decimal(str(original)) - Decimal(str(price))) / Decimal(str(original))) * 100)
                if original and Decimal(str(original)) > Decimal(str(price))
                else None
            )
            products.append(
                NormalizedProduct(
                    marketplace="mercado_livre",
                    external_id=str(item["id"]),
                    title=str(item["title"]),
                    image_url=str(item.get("thumbnail") or "").replace("http://", "https://"),
                    product_url=str(item.get("permalink") or ""),
                    price=Decimal(str(price)),
                    original_price=Decimal(str(original)) if original else None,
                    discount_percentage=discount,
                    sales_count=item.get("sold_quantity"),
                    stock_quantity=item.get("available_quantity"),
                    category_id=item.get("category_id"),
                    category_name=category_names.get(str(item.get("category_id"))),
                    shop_id=(
                        str(item["seller"]["id"])
                        if isinstance(item.get("seller"), dict) and item["seller"].get("id")
                        else None
                    ),
                    shop_name=(
                        str(item["seller"].get("nickname") or "") or None
                        if isinstance(item.get("seller"), dict)
                        else None
                    ),
                )
            )
        return products


class ShopeeProvider(MarketplaceProvider):
    query = """
    query ProductOffers($keyword: String, $shopId: Int64, $itemId: Int64, $productCatId: Int, $isKeySeller: Boolean, $page: Int!, $limit: Int!) {
      productOfferV2(keyword: $keyword, shopId: $shopId, itemId: $itemId, productCatId: $productCatId, isKeySeller: $isKeySeller, listType: 2, sortType: 5, page: $page, limit: $limit) {
        nodes {
          itemId productName productLink offerLink imageUrl priceMin priceMax
          priceDiscountRate sales ratingStar commissionRate commission shopId shopName productCatIds
        }
        pageInfo { page limit hasNextPage }
      }
    }
    """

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
            "shopId": int(filters["shop_id"]) if filters.get("shop_id") else None,
            "itemId": int(filters["item_id"]) if filters.get("item_id") else None,
            "productCatId": (
                int(filters["product_cat_id"]) if filters.get("product_cat_id") else None
            ),
            "isKeySeller": filters.get("is_key_seller"),
            "page": min(max(int(filters.get("page", 1)), 1), 100),
            "limit": min(max(int(filters.get("limit", 50)), 1), 50),
        }
        payload, authorization = self.signed_request(
            settings.shopee_app_id, settings.shopee_secret, self.query, variables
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
        if result.get("errors"):
            error = result["errors"][0]
            extension = error.get("extensions") or {}
            code = extension.get("code")
            message = extension.get("message") or error.get("message") or "Erro desconhecido"
            suffix = f" ({code})" if code else ""
            raise MarketplaceError(f"Shopee recusou a consulta{suffix}: {message}")

        nodes = (((result.get("data") or {}).get("productOfferV2") or {}).get("nodes") or [])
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
            ))
        return products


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


def provider_for(marketplace: str) -> MarketplaceProvider:
    if marketplace == "mercado_livre":
        return MercadoLivreProvider()
    if marketplace == "shopee":
        return ShopeeProvider()
    raise MarketplaceError("Marketplace não suportado.")
