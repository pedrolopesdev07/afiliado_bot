"""Import affiliate CSVs and enrich exact products without replacing affiliate links."""
import csv
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db.base import CandidateStatus, MarketplaceCategory, ProductCandidate
from app.services.automation import message_for
from app.services.marketplaces import NormalizedProduct, ShopeeProvider

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 1000
HEADERS = {"Item Id", "Item Name", "Price", "Sales", "Nome da loja",
           "Commission Rate", "Commission", "Product Link", "Offer Link"}


@dataclass
class CsvProduct(NormalizedProduct):
    price_estimated: bool = False


def number(value: str, maximum: Decimal, *, positive=False) -> Decimal:
    value = value.strip().replace("R$", "").replace("%", "").replace(" ", "")
    suffix = re.search(r"(mil|mi|k)$", value.lower())
    multiplier = Decimal(1)
    if suffix:
        multiplier = Decimal(1000000 if suffix[1] == "mi" else 1000)
        value = value[:suffix.start()]
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    try:
        result = Decimal(value) * multiplier
    except InvalidOperation:
        raise ValueError("Valor numérico inválido.") from None
    if not result.is_finite() or result < 0 or result > maximum or (positive and result == 0):
        raise ValueError("Valor numérico fora do limite permitido.")
    if result != result.quantize(Decimal("0.01")):
        raise ValueError("Use no máximo duas casas decimais.")
    return result


def shopee_url(value: str) -> str:
    url = urlsplit(value)
    if (len(value) > 2048 or re.search(r"\s", value) or url.scheme != "https"
            or url.hostname not in {"shopee.com.br", "www.shopee.com.br", "s.shopee.com.br"}
            or url.username or url.password or url.port not in {None, 443}):
        raise ValueError("O link deve ser HTTPS de um domínio Shopee válido.")
    return value


def parse_csv(content: bytes):
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Selecione um CSV não vazio de até 5 MB.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError:
            raise ValueError("Não foi possível ler a codificação do CSV.") from None
    if "\x00" in text:
        raise ValueError("Envie o arquivo CSV exportado pela Shopee.")
    if not text.strip():
        raise ValueError("O CSV não contém produtos.")
    first = text.splitlines()[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        fieldnames = reader.fieldnames
    except csv.Error:
        raise ValueError("Cabeçalho CSV malformado.") from None
    if not fieldnames:
        raise ValueError("CSV sem cabeçalho.")
    reader.fieldnames = [name.strip() for name in reader.fieldnames]
    if not HEADERS.issubset(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("Cabeçalho inválido. Use o CSV BatchProductLinks exportado pela Shopee.")
    products, errors, seen = [], [], set()
    total = duplicates = 0
    try:
        for row in reader:
            total += 1
            if total > MAX_ROWS:
                raise ValueError("Importe no máximo 1.000 produtos por arquivo.")
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("Quantidade de colunas inválida.")
                row = {key: value.strip() for key, value in row.items()}
                identity = row["Item Id"]
                if not re.fullmatch(r"[0-9]{1,30}", identity):
                    raise ValueError("Item Id inválido.")
                title = row["Item Name"]
                if not 5 <= len(title) <= 500:
                    raise ValueError("O nome precisa ter entre 5 e 500 caracteres.")
                product_url = shopee_url(row["Product Link"])
                match = re.fullmatch(r"/product/([0-9]+)/([0-9]+)", urlsplit(product_url).path.rstrip("/"))
                if not match or match[2] != identity:
                    raise ValueError("Product Link não corresponde ao Item Id.")
                sales_text = row["Sales"].lower().replace(" ", "").removesuffix("+")
                sales = None
                if sales_text:
                    sales = int(number(sales_text, Decimal("2147483647")))
                    if sales > 2147483647:
                        raise ValueError("Quantidade de vendas fora do limite.")
                product = CsvProduct(
                    marketplace="shopee", external_id=identity, title=title,
                    image_url="", product_url=product_url,
                    price=number(row["Price"], Decimal("9999999999.99"), positive=True),
                    affiliate_url=shopee_url(row["Offer Link"]), sales_count=sales,
                    commission_rate=number(row["Commission Rate"], Decimal("100")),
                    estimated_commission=number(row["Commission"], Decimal("9999999999.99")),
                    shop_id=match[1], shop_name=row["Nome da loja"],
                    price_estimated=bool(re.search(r"(mil|mi|k)$", row["Price"].lower())),
                )
                if len(message_for(product, product.affiliate_url)) > 1024:
                    raise ValueError("Nome e link geram um anúncio acima de 1.024 caracteres.")
                if identity in seen:
                    duplicates += 1
                    continue
                seen.add(identity)
                products.append(product)
            except ValueError as exc:
                errors.append({"line": reader.line_num, "message": str(exc)})
    except csv.Error:
        raise ValueError("CSV malformado. Exporte o arquivo novamente na Shopee.") from None
    if not total:
        raise ValueError("O CSV não contém produtos.")
    return products, errors, total, duplicates


async def import_csv(session, user_id, content: bytes, generated_at: datetime):
    products, errors, total, duplicates = parse_csv(content)
    existing = set((await session.scalars(select(ProductCandidate.external_id).where(
        ProductCandidate.user_id == user_id, ProductCandidate.marketplace == "shopee",
        ProductCandidate.external_id.in_([p.external_id for p in products]),
    ))).all())
    duplicates += sum(p.external_id in existing for p in products)
    products = [p for p in products if p.external_id not in existing]
    details, failures = await ShopeeProvider().product_details([(p.shop_id, p.external_id) for p in products])
    categories = await category_names(session)
    enriched = 0
    for product in products:
        detail = details.get((product.shop_id, product.external_id))
        if detail:
            for field in ("image_url", "rating", "sales_count", "category_id", "category_ids",
                          "commission_rate", "estimated_commission"):
                value = getattr(detail, field)
                if value is not None and value != "":
                    setattr(product, field, value)
            if detail.price.is_finite() and 0 < detail.price <= Decimal("9999999999.99"):
                product.price = detail.price
                product.price_estimated = False
                product.original_price = detail.original_price
                product.discount_percentage = detail.discount_percentage
            product.category_name = categories.get(product.category_id)
            enriched += 1
    ids = []
    now = datetime.now(UTC)
    for product in products:
        statement = insert(ProductCandidate).values(
            user_id=user_id, marketplace="shopee", external_id=product.external_id,
            title=product.title, product_url=product.product_url, image_url=product.image_url,
            affiliate_url=product.affiliate_url, affiliate_generated_at=generated_at,
            affiliate_registered_at=now, current_price=product.price,
            original_price=product.original_price, discount_percentage=product.discount_percentage,
            rating=product.rating, marketplace_category_id=product.category_id,
            category_name=product.category_name,
            sales_count=product.sales_count, status=CandidateStatus.pending_review,
            message_text=message_for(product, product.affiliate_url).replace(
                "Por: ", "Por aproximadamente: " if product.price_estimated else "Por: "),
            direct_commission_rate=product.commission_rate,
            estimated_direct_commission=product.estimated_commission,
            discovery_metadata={"source": "shopee_csv", "shop_name": product.shop_name,
                                "shop_id": product.shop_id, "price_estimated": product.price_estimated,
                                "api_enriched": (product.shop_id, product.external_id) in details},
        ).on_conflict_do_nothing(
            index_elements=["user_id", "marketplace", "external_id"],
        ).returning(ProductCandidate.id)
        identity = await session.scalar(statement)
        if identity:
            ids.append(str(identity))
        else:
            duplicates += 1
    await session.commit()
    return {"total": total, "imported": len(ids), "duplicates": duplicates,
            "invalid": len(errors), "errors": errors, "candidate_ids": ids,
            "enriched": enriched, "with_image": sum(bool(p.image_url) for p in products),
            "enrichment_warnings": [{"title": p.title, "message": failures[(p.shop_id, p.external_id)]}
                                    for p in products if (p.shop_id, p.external_id) in failures],
            "estimated_prices": [{"title": p.title, "price": str(p.price)}
                                 for p in products if p.price_estimated]}


async def category_names(session):
    rows = (await session.execute(select(MarketplaceCategory.external_id, MarketplaceCategory.name)
                                 .where(MarketplaceCategory.marketplace == "shopee"))).all()
    return dict(rows)


async def complete_pending(session, user_id):
    """Fill missing review data only; re-check and lock after the network requests."""
    candidates = (await session.scalars(select(ProductCandidate).where(
        ProductCandidate.user_id == user_id, ProductCandidate.marketplace == "shopee",
        ProductCandidate.status == CandidateStatus.pending_review,
    ).order_by(ProductCandidate.created_at.desc()).limit(MAX_ROWS))).all()
    selected = []
    for item in candidates:
        match = re.fullmatch(r"/product/([0-9]+)/([0-9]+)/?", urlsplit(item.product_url).path)
        if ((item.discovery_metadata or {}).get("source") == "shopee_csv" and match
                and match[2] == item.external_id
                and (not item.image_url or item.rating is None or not item.marketplace_category_id)):
            selected.append((item.id, (match[1], match[2])))
    details, failures = await ShopeeProvider().product_details([pair for _, pair in selected])
    names = await category_names(session)
    updated = with_image = 0
    for identity, pair in selected:
        detail = details.get(pair)
        if not detail:
            continue
        item = await session.scalar(select(ProductCandidate).where(
            ProductCandidate.id == identity, ProductCandidate.user_id == user_id,
            ProductCandidate.status == CandidateStatus.pending_review,
        ).with_for_update().execution_options(populate_existing=True))
        if not item:
            continue
        changed = False
        for field, value in {"image_url": detail.image_url, "rating": detail.rating,
                             "marketplace_category_id": detail.category_id,
                             "category_name": names.get(detail.category_id),
                             "sales_count": detail.sales_count}.items():
            if getattr(item, field) in (None, "") and value not in (None, ""):
                setattr(item, field, value)
                changed = True
                if field == "image_url":
                    with_image += 1
        updated += int(changed)
    await session.commit()
    return {"checked": len(selected), "updated": updated, "with_image": with_image,
            "unavailable": len(failures)}
