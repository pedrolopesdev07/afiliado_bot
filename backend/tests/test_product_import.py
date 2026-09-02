import json

import pytest

from app.services.product_import import ProductImporter, ProductImportError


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
        '<img src="https://http2.mlstatic.com/fone.jpg">'
        '<a href="https://www.mercadolivre.com.br/fone-bluetooth/p/MLB12345678?wid=MLB999999999" '
        'class="poly-component__title">Fone Bluetooth</a>'
        '<s aria-label="Antes: 199 reais"></s>'
        '<span aria-label="Agora: 99 reais com 90 centavos"></span>'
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
