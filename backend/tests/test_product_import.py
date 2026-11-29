import json
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.services.marketplaces import MarketplaceError
from app.services.product_import import ImportedProduct, ProductImporter, ProductImportError


@pytest.mark.asyncio
@pytest.mark.parametrize("identity,sale,retail,symbol,expected", [
    ("123", "70.67", "100.95", "R$", Decimal("100.95")),
    ("999", "70.67", "100.95", "R$", None),
    ("123", "80.00", "100.95", "R$", None),
    ("123", "70.67", "70.67", "R$", None),
    ("123", "70.67", "100.95", "$", None),
])
async def test_shein_original_requires_same_product_price_and_currency(monkeypatch, identity, sale, retail, symbol, expected):
    url = "https://br.shein.com/product-p-123.html"
    product = {"@type": "Product", "name": "Blusa", "image": "https://example.test/i.jpg",
               "offers": {"price": "70.67", "priceCurrency": "BRL"}}
    data = {"modules": {"productInfo": {"goods_id": identity}, "priceInfo": {
        "salePrice": {"amount": sale, "amountWithSymbol": symbol + sale},
        "retailPrice": {"amount": retail, "amountWithSymbol": symbol + retail},
    }}}
    html = (f'<script type="application/ld+json">{json.dumps(product)}</script>'
            f'<script>window.gbRawData = {json.dumps(data)}; throw new Error("never execute");</script>')
    importer = ProductImporter()
    monkeypatch.setattr(importer, "_download", AsyncMock(return_value=(url, html)))
    result = await importer.import_url(url)
    assert result.original_price == expected
    assert result.price == Decimal("70.67")
    assert result.discount_percentage == (29 if expected else None)


@pytest.mark.parametrize("html", ["", "window.gbRawData = broken", "window.gbRawData = null", 'window.gbRawData = {"modules": []}'])
def test_shein_original_tolerates_absent_or_changed_page_data(html):
    assert ProductImporter()._shein_original_price(html, "123", Decimal("70.67")) is None


@pytest.mark.asyncio
async def test_imports_product_from_json_ld(monkeypatch):
    payload = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Fone Bluetooth",
        "image": "https://http2.mlstatic.com/image.jpg",
        "offers": {"@type": "Offer", "price": "129.90", "priceCurrency": "BRL"},
    }
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'
    importer = ProductImporter()

    async def download(_):
        return "https://produto.mercadolivre.com.br/MLB-123", html

    monkeypatch.setattr(importer, "_download", download)
    product = await importer.import_url("https://produto.mercadolivre.com.br/MLB-123")
    assert product.title == "Fone Bluetooth"
    assert str(product.price) == "129.90"
    assert product.marketplace == "mercado_livre"


@pytest.mark.asyncio
async def test_rejects_page_without_real_product_data(monkeypatch):
    importer = ProductImporter()

    async def download(_):
        return "https://shopee.com.br/product", "<html><title>Bloqueado</title></html>"

    monkeypatch.setattr(importer, "_download", download)
    with pytest.raises(ProductImportError):
        await importer.import_url("https://shopee.com.br/product")


@pytest.mark.asyncio
async def test_reports_expired_shopee_short_link(monkeypatch):
    importer = ProductImporter()

    async def download(_):
        return "https://shope.ee/error_page", "<html></html>"

    monkeypatch.setattr(importer, "_download", download)
    with pytest.raises(ProductImportError, match="inválido ou expirou"):
        await importer.import_url("https://s.shopee.com.br/invalid")


@pytest.mark.asyncio
async def test_resolves_mercado_livre_social_link_to_featured_product(monkeypatch):
    social_html = (
        '<div class="poly-card">'
        '<img src="https://http2.mlstatic.com/fone.jpg">'
        '<a href="https://www.mercadolivre.com.br/fone-bluetooth/p/MLB12345678?wid=MLB999999999" '
        'class="poly-component__title">Fone Bluetooth</a>'
        '<s aria-label="Antes: 199 reais"></s>'
        '<span aria-label="Agora: 99 reais com 90 centavos"></span>'
        '</div>'
    )
    importer = ProductImporter()

    async def download(_):
        return "https://www.mercadolivre.com.br/social/perfil", social_html

    monkeypatch.setattr(importer, "_download", download)
    imported = await importer.import_url("https://meli.la/exemplo")
    assert imported.title == "Fone Bluetooth"
    assert imported.external_id == "MLB999999999"
    assert str(imported.price) == "99.9"
    assert str(imported.original_price) == "199"


@pytest.mark.asyncio
async def test_shopee_api_precedes_html_download(monkeypatch):
    importer = ProductImporter()
    expected = ImportedProduct("shopee", "1:2", "Fone", "https://example.test/image.jpg",
                               "https://shopee.com.br/product/1/2", Decimal("99"))
    official = AsyncMock(return_value=expected)
    download = AsyncMock(side_effect=AssertionError("HTML must not be required"))
    monkeypatch.setattr(importer, "_import_shopee_api", official)
    monkeypatch.setattr(importer, "_download", download)
    assert await importer.import_url(expected.product_url) == expected
    official.assert_awaited_once_with(expected.product_url)
    download.assert_not_awaited()


def social_card(title, price, image):
    return (f'<div class="poly-card other"><div><img src="{image}" /></div>'
            f'<a class="other poly-component__title" href="https://www.mercadolivre.com.br/p/MLB123">{title}</a>'
            f'<span aria-label="Agora: {price} reais"></span></div>')


@pytest.mark.parametrize("current,previous,expected", [
    ("Agora: 272 reais com 65 centavos", "Antes: 599 reais", "272.65"),
    ("Ahora: 272 reales con 65 centavos", "Antes: 599 reales", "272.65"),
    ("Ahora: 1.272 reales", "Antes: 1.599 reales con 90 centavos", "1272"),
])
def test_social_import_accepts_portuguese_and_spanish_price_labels(current, previous, expected):
    html = social_card("Relógio", "100", "https://example.test/watch.jpg")
    html = html.replace('aria-label="Agora: 100 reais"', f'aria-label="{current}"')
    html = html.replace('</div>', f'<s aria-label="{previous}"></s></div>', 1)
    result = ProductImporter()._import_mercado_livre_social(html)
    assert result.price == Decimal(expected)
    assert result.original_price == Decimal("1599.90" if "1.599" in previous else "599")
    assert result.title == "Relógio"
    assert result.image_url == "https://example.test/watch.jpg"


def test_social_import_never_uses_neighbor_image_or_price():
    html = social_card("Primeiro", "100", "https://example.test/first.jpg")
    html += social_card("Segundo", "900", "https://example.test/second.jpg")
    result = ProductImporter()._import_mercado_livre_social(html)
    assert (result.title, result.price, result.image_url) == (
        "Primeiro", Decimal("100"), "https://example.test/first.jpg")


def test_incomplete_social_card_does_not_borrow_neighbor_fields():
    html = social_card("Primeiro", "100", "")
    html += social_card("Segundo", "900", "https://example.test/second.jpg")
    with pytest.raises(ProductImportError):
        ProductImporter()._import_mercado_livre_social(html)


@pytest.mark.asyncio
async def test_short_shopee_link_can_use_api_after_blocked_html(monkeypatch):
    import httpx

    importer = ProductImporter()
    monkeypatch.setattr(importer, "_validate_url", lambda value: value)
    responses = [httpx.Response(302, headers={"location": "https://shopee.com.br/product/1/2"},
                                request=httpx.Request("GET", "https://shope.ee/abc")),
                 httpx.Response(403, request=httpx.Request("GET", "https://shopee.com.br/product/1/2"))]
    monkeypatch.setattr(httpx.AsyncClient, "send", AsyncMock(side_effect=responses))
    expected = ImportedProduct("shopee", "1:2", "Fone", "https://example.test/i.jpg",
                               "https://shopee.com.br/product/1/2", Decimal("99"))
    monkeypatch.setattr(importer, "_import_shopee_api", AsyncMock(return_value=expected))
    assert await importer.import_url("https://shope.ee/abc") == expected


@pytest.mark.asyncio
async def test_shopee_keeps_html_fallback_when_api_is_unavailable(monkeypatch):
    importer = ProductImporter()
    url = "https://shopee.com.br/product/1/2"
    official = AsyncMock(side_effect=MarketplaceError("API indisponível"))
    monkeypatch.setattr(importer, "_import_shopee_api", official)
    html = '<meta property="og:title" content="Fone"><meta property="og:image" content="https://example.test/i.jpg"><meta property="product:price:amount" content="99.90">'
    monkeypatch.setattr(importer, "_download", AsyncMock(return_value=(url, html)))
    result = await importer.import_url(url)
    assert result.price == Decimal("99.90")
    official.assert_awaited_once()
