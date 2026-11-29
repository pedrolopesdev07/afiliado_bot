import hashlib
import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from app.services.marketplaces import MarketplaceError, ShopeeProvider


class ProductImportError(Exception):
    pass


@dataclass
class ImportedProduct:
    marketplace: str
    external_id: str
    title: str
    image_url: str
    product_url: str
    price: Decimal
    original_price: Decimal | None = None
    discount_percentage: int | None = None
    installments: int | None = None
    installment_value: Decimal | None = None
    category: str | None = None


class ProductPageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.json_ld: list[str] = []
        self._json_buffer: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs if value}
        if tag.lower() == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            if key and values.get("content"):
                self.meta[key] = unescape(values["content"])
        if tag.lower() == "script" and "ld+json" in values.get("type", "").lower():
            self._json_buffer = []

    def handle_data(self, data: str) -> None:
        if self._json_buffer is not None:
            self._json_buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._json_buffer is not None:
            self.json_ld.append("".join(self._json_buffer))
            self._json_buffer = None


class SocialCardParser(HTMLParser):
    """Keep product fields inside their own card, independent of attribute order."""

    void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.cards: list[dict] = []
        self.card: dict | None = None
        self.depth = 0
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if self.card is None and "poly-card" in classes:
            self.card = {"title": "", "images": [], "labels": [], "url": ""}
            self.depth = 0
        if self.card is None:
            return
        if tag not in self.void_tags:
            self.depth += 1
        if tag == "a" and "poly-component__title" in classes:
            self.card["url"] = values.get("href") or ""
            self.in_title = True
        if tag == "img":
            url = values.get("data-src") or values.get("src") or ""
            if urlparse(url).scheme in {"http", "https"}:
                self.card["images"].append(url)
        if values.get("aria-label"):
            self.card["labels"].append(values["aria-label"])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void_tags:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.card is not None and self.in_title:
            self.card["title"] += data

    def handle_endtag(self, tag):
        if self.card is None or tag in self.void_tags:
            return
        if tag == "a":
            self.in_title = False
        self.depth -= 1
        if self.depth == 0:
            self.cards.append(self.card)
            self.card = None
            self.in_title = False


class ProductImporter:
    allowed_domains = (
        "mercadolivre.com.br",
        "mercadolivre.com",
        "meli.la",
        "shopee.com.br",
        "shope.ee",
        "shein.com",
    )

    def _validate_url(self, value: str) -> str:
        try:
            parsed = urlparse(value.strip())
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
                raise ValueError
        except ValueError as exc:
            raise ProductImportError("Informe um link válido do Mercado Livre, Shopee ou SHEIN.") from exc
        if not any(host == domain or host.endswith(f".{domain}") for domain in self.allowed_domains):
            raise ProductImportError("Use um link do Mercado Livre, Shopee ou SHEIN.")
        try:
            addresses = {item[4][0] for item in socket.getaddrinfo(host, None)}
        except OSError as exc:
            raise ProductImportError("Não foi possível localizar o endereço da oferta.") from exc
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ProductImportError("O endereço informado não é público.")
        return value.strip()

    async def _download(self, value: str) -> tuple[str, str]:
        current = self._validate_url(value)
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; OfertaBot/1.0)",
            "Accept-Language": "pt-BR,pt;q=0.9",
        }
        async with httpx.AsyncClient(headers=headers, timeout=15) as client:
            for _ in range(5):
                try:
                    request = client.build_request("GET", current)
                    response = await client.send(request, stream=True, follow_redirects=False)
                    try:
                        content = bytearray()
                        if not response.is_redirect and response.is_success:
                            async for chunk in response.aiter_bytes(65536):
                                if len(content) + len(chunk) > 5 * 1024 * 1024:
                                    raise ProductImportError("Página acima do limite de 5 MB.")
                                content.extend(chunk)
                    finally:
                        await response.aclose()
                except httpx.RequestError as exc:
                    raise ProductImportError("Não foi possível consultar o marketplace. Tente novamente.") from exc
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        break
                    current = self._validate_url(urljoin(current, location))
                    continue
                if response.status_code >= 400:
                    host = (response.url.host or "").lower()
                    if (host == "shopee.com.br" or host.endswith(".shopee.com.br")) and self._shopee_identity(str(response.url)):
                        # A short link can resolve successfully even when the
                        # destination refuses HTML. Its IDs still work via API.
                        return str(response.url), ""
                    raise ProductImportError(
                        "O marketplace bloqueou a leitura desse link. Tente o link completo do produto."
                    )
                if "mercado" in (response.url.host or "") or response.url.host == "meli.la":
                    response.encoding = "utf-8"
                return str(response.url), content.decode(response.encoding or "utf-8", errors="replace")
        raise ProductImportError("O link possui redirecionamentos demais.")

    @staticmethod
    def _find_product(value):
        if isinstance(value, dict):
            kind = value.get("@type")
            if kind == "Product" or (isinstance(kind, list) and "Product" in kind):
                return value
            for child in value.values():
                found = ProductImporter._find_product(child)
                if found:
                    return found
        if isinstance(value, list):
            for child in value:
                found = ProductImporter._find_product(child)
                if found:
                    return found
        return None

    @staticmethod
    def _decimal(value) -> Decimal | None:
        if value is None:
            return None
        cleaned = re.sub(r"[^0-9,.]", "", str(value))
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".")
        try:
            return Decimal(cleaned)
        except (InvalidOperation, ValueError):
            return None

    def _shein_original_price(self, html: str, identity: str, price: Decimal) -> Decimal | None:
        # Read inert page data only; never execute the site's JavaScript. The
        # SEO offer and retail price must describe the same product and price.
        match = re.search(r"window\.gbRawData\s*=\s*", html)
        if not match:
            return None
        try:
            data, _ = json.JSONDecoder().raw_decode(html[match.end():])
        except (json.JSONDecodeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        modules = data.get("modules")
        if not isinstance(modules, dict):
            return None
        product = modules.get("productInfo")
        prices = modules.get("priceInfo")
        if not isinstance(product, dict) or str(product.get("goods_id")) != identity or not isinstance(prices, dict):
            return None
        sale, retail = prices.get("salePrice"), prices.get("retailPrice")
        if not isinstance(sale, dict) or not isinstance(retail, dict):
            return None
        # amountWithSymbol establishes the currency of this separate price pair.
        if not all(str(value.get("amountWithSymbol", "")).startswith("R$") for value in (sale, retail)):
            return None
        current = self._decimal(sale.get("amount"))
        original = self._decimal(retail.get("amount"))
        if current == price and original is not None and original > price:
            return original
        return None

    def _import_mercado_livre_social(self, html: str) -> ImportedProduct:
        parser = SocialCardParser()
        parser.feed(html)
        card = next((card for card in parser.cards if card["url"]), None)
        if not card:
            raise ProductImportError(
                "Esse link do Mercado Livre não contém uma oferta principal identificável."
            )
        product_url = card["url"]
        title = card["title"].strip()
        context = "\n".join(card["labels"])
        images = card["images"]
        current = re.search(
            r'(?:Agora|Ahora):\s*([\d.]+)\s*(?:reais|reales)(?:\s+(?:com|con)\s+(\d+)\s+centavos)?',
            context,
            re.IGNORECASE,
        )
        previous = re.search(
            r'Antes:\s*([\d.]+)\s*(?:reais|reales)(?:\s+(?:com|con)\s+(\d+)\s+centavos)?',
            context,
            re.IGNORECASE,
        )

        def money(match: re.Match | None) -> Decimal | None:
            if not match:
                return None
            return Decimal(match.group(1).replace(".", "")) + Decimal(match.group(2) or 0) / 100

        price = money(current)
        original = money(previous)
        if not title or not images or price is None:
            raise ProductImportError(
                "Não consegui ler os dados do produto destacado nesse link do Mercado Livre."
            )
        item = re.search(r"[?&]wid=(MLB\d+)", product_url, re.IGNORECASE)
        if not item:
            item = re.search(r"/p/(MLB\d+)", product_url, re.IGNORECASE)
        external_id = item.group(1).upper() if item else hashlib.sha256(product_url.encode()).hexdigest()[:24]
        discount = int(((original - price) / original) * 100) if original and original > price else None
        return ImportedProduct(
            marketplace="mercado_livre",
            external_id=external_id,
            title=title,
            image_url=images[0],
            product_url=product_url,
            price=price,
            original_price=original,
            discount_percentage=discount,
        )

    @staticmethod
    def _shopee_identity(value: str) -> tuple[str, str] | None:
        parsed = urlparse(value)
        patterns = (
            r"/product/(\d+)/(\d+)",
            r"-i\.(\d+)\.(\d+)(?:[/?]|$)",
            r"/opaanlp/(\d+)/(\d+)",
        )
        for pattern in patterns:
            match = re.search(pattern, parsed.path, re.IGNORECASE)
            if match:
                return match.group(1), match.group(2)
        query = parse_qs(parsed.query)
        shop_id, item_id = query.get("shopid", [""])[0], query.get("itemid", [""])[0]
        return (shop_id, item_id) if shop_id.isascii() and shop_id.isdigit() and item_id.isascii() and item_id.isdigit() else None

    async def _import_shopee_api(self, value: str) -> ImportedProduct | None:
        identity = self._shopee_identity(value)
        if not identity:
            return None
        shop_id, item_id = identity
        products = await ShopeeProvider().search_offers(
            {"shop_id": shop_id, "item_id": item_id, "limit": 1}, ""
        )
        if not products:
            return None
        product = products[0]
        return ImportedProduct(
            marketplace=product.marketplace, external_id=product.external_id,
            title=product.title, image_url=product.image_url,
            product_url=product.product_url, price=product.price,
            original_price=product.original_price,
            discount_percentage=product.discount_percentage,
        )

    async def import_url(self, value: str) -> ImportedProduct:
        api_error = None
        attempted_identity = None
        host = (urlparse(value).hostname or "").lower()
        if host == "shopee.com.br" or host.endswith(".shopee.com.br"):
            if urlparse(value).scheme not in {"http", "https"}:
                raise ProductImportError("Informe um link HTTP ou HTTPS válido.")
            try:
                attempted_identity = self._shopee_identity(value)
                official = await self._import_shopee_api(value)
            except MarketplaceError as exc:
                api_error = str(exc)
                official = None
            if official:
                return official
        try:
            final_url, html = await self._download(value)
        except ProductImportError as exc:
            if api_error:
                raise ProductImportError(f"{api_error} Também não foi possível ler a página do produto.") from exc
            raise
        if "shope.ee/error_page" in final_url:
            raise ProductImportError(
                "A Shopee informou que esse link curto é inválido ou expirou. Gere um novo link no produto e tente novamente."
            )
        if "/social/" in final_url:
            return self._import_mercado_livre_social(html)
        if "shopee.com.br" in (urlparse(final_url).hostname or "") and self._shopee_identity(final_url) != attempted_identity:
            try:
                official = await self._import_shopee_api(final_url)
            except MarketplaceError as exc:
                api_error = str(exc)
                official = None
            if official:
                return official
        parser = ProductPageParser()
        parser.feed(html)
        product = None
        for block in parser.json_ld:
            try:
                product = self._find_product(json.loads(block))
            except json.JSONDecodeError:
                continue
            if product:
                break

        offers = product.get("offers", {}) if product else {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        title = (product or {}).get("name") or parser.meta.get("og:title")
        image = (product or {}).get("image") or parser.meta.get("og:image")
        if isinstance(image, list):
            image = image[0] if image else None
        if isinstance(image, dict):
            image = image.get("url")
        price = self._decimal(offers.get("price") or parser.meta.get("product:price:amount"))
        original = self._decimal(parser.meta.get("product:original_price:amount"))
        if not title or not image or price is None:
            if api_error:
                raise ProductImportError(f"{api_error} A página também não disponibilizou os dados do produto.")
            if "shopee.com.br" in (urlparse(final_url).hostname or ""):
                raise ProductImportError(
                    "O link é válido, mas a Shopee bloqueou título, imagem e preço para consultas externas. "
                    "Essa integração precisa de acesso oficial à API da Shopee."
                )
            raise ProductImportError(
                "Não consegui identificar título, imagem e preço. Tente o link completo da página do produto."
            )
        host = (urlparse(final_url).hostname or "").lower()
        marketplace = "mercado_livre" if "mercado" in host or "meli.la" in host else "shopee"
        match = re.search(r"(?:MLB-?|item/)([A-Za-z0-9]+)", final_url, re.IGNORECASE)
        if host == "shein.com" or host.endswith(".shein.com"):
            marketplace = "shein"
            match = re.search(r"-p-(\d+)\.html$", urlparse(final_url).path)
            if not match:
                raise ProductImportError("Use um link de produto SHEIN ou um link afiliado que abra o produto.")
            currency = offers.get("priceCurrency") or parser.meta.get("product:price:currency")
            if currency != "BRL":
                raise ProductImportError("A SHEIN precisa informar o preço em BRL. Use o link brasileiro ou importe a captura da extensão.")
            original = self._shein_original_price(html, match.group(1), price) or original
        external_id = match.group(1) if match else hashlib.sha256(final_url.encode()).hexdigest()[:24]
        discount = None
        if original and original > price:
            discount = int(((original - price) / original) * 100)
        return ImportedProduct(
            marketplace=marketplace,
            external_id=external_id,
            title=unescape(str(title)).strip(),
            image_url=str(image),
            product_url=final_url,
            price=price,
            original_price=original,
            discount_percentage=discount,
        )
