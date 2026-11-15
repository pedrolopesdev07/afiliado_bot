"""Generate reviewable ads from pasted Shopee links without publishing."""
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.db.base import CandidateStatus, ProductCandidate, User
from app.services.automation import message_for
from app.services.marketplaces import NormalizedProduct
from app.services.product_import import ProductImporter, ProductImportError


async def import_link(session, user_id, url, generated_at):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in {
        "shopee.com.br", "www.shopee.com.br", "s.shopee.com.br", "shope.ee"
    } or parsed.username or parsed.password or parsed.port not in (None, 443)
            or any(char.isspace() for char in url)):
        raise HTTPException(422, "Cole um link HTTPS válido da Shopee.")
    importer = ProductImporter()
    identity = importer._shopee_identity(url)
    lookup = [ProductCandidate.product_url == url, ProductCandidate.affiliate_url == url]
    if identity:
        lookup.append(ProductCandidate.external_id == identity[1])
    candidate = await session.scalar(select(ProductCandidate).where(
        ProductCandidate.user_id == user_id, ProductCandidate.marketplace == "shopee", or_(*lookup)))
    imported = None
    if not candidate:
        try:
            imported = await importer.import_url(url)
        except ProductImportError as exc:
            raise HTTPException(422, str(exc)) from exc
        if imported.marketplace != "shopee":
            raise HTTPException(422, "O link não corresponde a um produto Shopee.")
    # Serialize repeated pasted links and preserve already-approved candidates.
    await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if candidate:
        candidate = await session.scalar(select(ProductCandidate).where(
            ProductCandidate.id == candidate.id, ProductCandidate.user_id == user_id
        ).with_for_update().execution_options(populate_existing=True))
    if imported:
        candidate = await session.scalar(select(ProductCandidate).where(
            ProductCandidate.user_id == user_id, ProductCandidate.marketplace == "shopee",
            ProductCandidate.external_id == imported.external_id).with_for_update())
    if candidate and candidate.status != CandidateStatus.pending_review:
        raise HTTPException(409, "Este produto já foi revisado. Gerencie-o na Automação.")
    if not candidate:
        candidate = ProductCandidate(user_id=user_id, marketplace="shopee",
            external_id=imported.external_id, title=imported.title, product_url=imported.product_url,
            image_url=imported.image_url, current_price=imported.price,
            original_price=imported.original_price, discount_percentage=imported.discount_percentage,
            category_name=imported.category, status=CandidateStatus.pending_review,
            discovery_metadata={"source": "shopee_links"})
        session.add(candidate)
    candidate.affiliate_url = url
    candidate.affiliate_generated_at = generated_at
    candidate.affiliate_registered_at = datetime.now(UTC)
    candidate.message_text = message_for(NormalizedProduct(
        marketplace="shopee", external_id=candidate.external_id, title=candidate.title,
        product_url=candidate.product_url, image_url=candidate.image_url or "",
        price=candidate.current_price, original_price=candidate.original_price,
        discount_percentage=candidate.discount_percentage, category_name=candidate.category_name,
    ), url)
    await session.commit()
    return {"id": str(candidate.id), "title": candidate.title, "message_text": candidate.message_text}
