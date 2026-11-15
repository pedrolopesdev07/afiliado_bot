import hashlib
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    AffiliateSelectionItem,
    CandidateStatus,
    Offer,
    OfferStatus,
    Product,
    ProductCandidate,
)
from app.services.copy import CopyGenerator

MAX_LINKS_PER_BATCH = 30
MAX_SELECTION_ITEMS = 500


def validate_link(value: str, marketplace: str = "mercado_livre") -> str:
    value = value.strip()
    try:
        url = urlparse(value)
        host = (url.hostname or "").lower()
        domains = ("aliexpress.com",) if marketplace == "aliexpress" else ("mercadolivre.com.br", "mercadolivre.com", "meli.la")
        valid_host = any(host == domain or host.endswith("." + domain) for domain in domains)
        if (
            url.scheme != "https"
            or not valid_host
            or url.username
            or url.password
            or url.port not in (None, 443)
            or any(c.isspace() or ord(c) < 32 for c in value)
            # Affiliate platforms legitimately add long signed/query parameters.
            # Store the URL as data (the database column is Text), while keeping
            # a bounded request size for abuse resistance.
            or len(value) > 8192
        ):
            raise ValueError
    except ValueError as exc:
        label = "AliExpress" if marketplace == "aliexpress" else "Mercado Livre"
        raise HTTPException(422, f"Use uma URL HTTPS válida do {label} por linha.") from exc
    return value


def parse_links(value: str, expected: int) -> list[str]:
    lines = value.strip().splitlines()
    if len(lines) != expected:
        raise HTTPException(
            422, "Quantidade de links recebidos diferente da quantidade de URLs enviadas."
        )
    if any(not line.strip() for line in lines):
        raise HTTPException(422, "Há uma linha vazia entre os links. Corrija sem alterar a ordem.")
    return [validate_link(line) for line in lines]


def candidate_snapshot(candidate: ProductCandidate, marketplace: str = "mercado_livre") -> dict:
    return {
        "marketplace": marketplace,
        "external_id": candidate.external_id,
        "title": candidate.title,
        "product_url": validate_link(candidate.product_url, marketplace),
        "image_url": candidate.image_url,
        "price": str(candidate.current_price),
        "original_price": str(candidate.original_price)
        if candidate.original_price is not None
        else None,
        "discount_percentage": candidate.discount_percentage,
        "category": candidate.category_name,
        "metadata": candidate.discovery_metadata or {},
        "collected_at": candidate.last_seen_at.isoformat() if candidate.last_seen_at else None,
    }


async def owned_selection(session: AsyncSession, selection_id, user_id, *, lock=False):
    stmt = select(AffiliateSelection).where(
        AffiliateSelection.id == selection_id, AffiliateSelection.user_id == user_id
    )
    if lock:
        stmt = stmt.with_for_update()
    selection = await session.scalar(stmt)
    if not selection:
        raise HTTPException(404, "Seleção não encontrada.")
    return selection


async def selection_items(session: AsyncSession, selection_id):
    return list(
        (
            await session.scalars(
                select(AffiliateSelectionItem)
                .where(
                    AffiliateSelectionItem.selection_id == selection_id,
                )
                .order_by(AffiliateSelectionItem.sequence)
            )
        ).all()
    )


async def freeze_selection(session: AsyncSession, selection: AffiliateSelection, version: int):
    if selection.status != "draft":
        return  # A repeated generation returns the same immutable batches.
    if selection.version != version:
        raise HTTPException(409, "A seleção mudou em outra aba. Atualize antes de gerar os lotes.")
    items = await selection_items(session, selection.id)
    if not items:
        raise HTTPException(422, "Selecione pelo menos um produto.")
    candidates = (
        await session.scalars(
            select(ProductCandidate)
            .where(
                ProductCandidate.id.in_([item.candidate_id for item in items]),
                ProductCandidate.user_id == selection.user_id,
            )
            .order_by(ProductCandidate.id)
            .with_for_update()
        )
    ).all()
    by_id = {candidate.id: candidate for candidate in candidates}
    if len(by_id) != len(items):
        raise HTTPException(409, "Um produto da seleção não está mais disponível.")
    for index, item in enumerate(items):
        candidate = by_id[item.candidate_id]
        if not (candidate.discovery_metadata or {}).get("available"):
            raise HTTPException(
                409, f"{candidate.title}: anúncio indisponível. Remova-o da seleção."
            )
        if index % MAX_LINKS_PER_BATCH == 0:
            batch = AffiliateBatch(
                selection_id=selection.id, number=index // MAX_LINKS_PER_BATCH + 1
            )
            session.add(batch)
            await session.flush()
        item.batch_id = batch.id
        item.batch_position = index % MAX_LINKS_PER_BATCH + 1
        item.snapshot = candidate_snapshot(candidate)
    selection.status = "batched"
    selection.version += 1
    await session.flush()


async def process_batch(
    session: AsyncSession, batch_id, user_id, value: str, overwrite_ids: list, *, marketplace="mercado_livre", confirmed_order=False
) -> AffiliateBatch:
    # Lock the parent first for a consistent lock order across every batch in a selection.
    batch = await session.scalar(
        select(AffiliateBatch)
        .join(AffiliateSelection)
        .where(AffiliateBatch.id == batch_id, AffiliateSelection.user_id == user_id)
    )
    if not batch:
        raise HTTPException(404, "Lote não encontrado.")
    selection = await owned_selection(session, batch.selection_id, user_id, lock=True)
    await session.refresh(batch)
    items = await selection_items(session, selection.id)
    items = sorted(
        (item for item in items if item.batch_id == batch.id), key=lambda item: item.batch_position
    )
    if any(item.snapshot.get("marketplace", "mercado_livre") != marketplace for item in items):
        raise HTTPException(409, "O lote pertence a outro marketplace.")
    limit = 150 if marketplace == "aliexpress" else MAX_LINKS_PER_BATCH
    if not items or len(items) > limit:
        raise HTTPException(409, "Composição do lote inválida.")
    errors = {}
    if marketplace == "aliexpress":
        from app.services.aliexpress_captures import parse_returned_links
        links = parse_returned_links(value, [item.snapshot["product_url"] for item in items], confirmed_order=confirmed_order, errors=errors)
    else:
        links = parse_links(value, len(items))
    digest = hashlib.sha256("\n".join(link or "" for link in links).encode()).hexdigest()
    if batch.status == "completed":
        if batch.input_digest != digest:
            raise HTTPException(
                409, "Este lote já foi concluído com outros links. Crie uma nova seleção."
            )
        return batch
    for item in items:
        if marketplace == "aliexpress":
            item.snapshot = {**item.snapshot, "affiliate_error": errors.get(item.snapshot["product_url"])}
    candidates = (
        await session.scalars(
            select(ProductCandidate)
            .where(
                ProductCandidate.id.in_([item.candidate_id for item in items]),
                ProductCandidate.user_id == user_id,
            )
            .order_by(ProductCandidate.id)
            .with_for_update()
        )
    ).all()
    by_id = {candidate.id: candidate for candidate in candidates}
    if len(by_id) != len(items) or any(c.marketplace != marketplace for c in candidates):
        raise HTTPException(409, "Um produto do lote não está mais disponível.")
    for item, link in zip(items, links, strict=True):
        candidate = by_id[item.candidate_id]
        # A pre-existing valid offer belongs to its own workflow. Only remove
        # unlinked pending candidates created before the portal return arrived.
        if not link and not candidate.affiliate_url and candidate.status == CandidateStatus.pending_review:
            candidate.status = CandidateStatus.rejected
            candidate.reviewed_at = datetime.now(UTC)
    pairs = [(item, link) for item, link in zip(items, links, strict=True) if link]
    items = [item for item, _ in pairs]
    links = [link for _, link in pairs]
    confirmed = set(overwrite_ids)
    conflicts = [
        str(item.candidate_id)
        for item, link in zip(items, links, strict=True)
        if by_id[item.candidate_id].affiliate_url
        and by_id[item.candidate_id].affiliate_url != link
        and item.candidate_id not in confirmed
    ]
    if conflicts:
        raise HTTPException(
            409,
            {
                "code": "AFFILIATE_LINK_CONFLICT",
                "message": "Há links afiliados existentes. Confirme a substituição dos itens indicados.",
                "candidate_ids": conflicts,
            },
        )
    generator = CopyGenerator()
    # Stable product lock order also prevents deadlocks between different users' batches.
    products = {}
    for item in sorted(items, key=lambda item: item.snapshot["external_id"]):
        snap = item.snapshot
        values = dict(
            marketplace=marketplace,
            external_id=snap["external_id"],
            title=snap["title"],
            product_url=snap["product_url"],
            image_url=snap["image_url"],
            price=Decimal(snap["price"]),
            original_price=Decimal(snap["original_price"]) if snap["original_price"] else None,
            discount_percentage=snap["discount_percentage"],
            category=snap["category"],
            product_metadata=snap["metadata"],
        )
        await session.execute(
            insert(Product)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[Product.marketplace, Product.external_id])
        )
        products[item.id] = await session.scalar(
            select(Product).where(
                Product.marketplace == marketplace, Product.external_id == snap["external_id"]
            )
        )
    for item, link in zip(items, links, strict=True):
        candidate = by_id[item.candidate_id]
        snap = item.snapshot
        product = products[item.id]
        copy_data = SimpleNamespace(
            title=snap["title"],
            category=snap["category"],
            price=Decimal(snap["price"]),
            original_price=Decimal(snap["original_price"]) if snap["original_price"] else None,
            discount_percentage=snap["discount_percentage"],
            product_url=snap["product_url"],
            installments=None,
            installment_value=None,
        )
        offer = Offer(
            user_id=user_id,
            product_id=product.id,
            affiliate_url=link,
            affiliate_generated_at=candidate.affiliate_generated_at if candidate.affiliate_url == link else None,
            affiliate_registered_at=(candidate.affiliate_registered_at or candidate.created_at) if candidate.affiliate_url == link else datetime.now(UTC),
            price_snapshot=copy_data.price,
            original_price_snapshot=copy_data.original_price,
            discount_snapshot=copy_data.discount_percentage,
            generated_text=generator.generate(copy_data, link),
            status=OfferStatus.ready,
            commission_category=candidate.category_name,
            estimated_direct_commission=candidate.estimated_direct_commission,
            estimated_indirect_commission=candidate.estimated_indirect_commission,
            estimated_coupon_commission=candidate.estimated_coupon_commission,
        )
        session.add(offer)
        await session.flush()
        item.affiliate_url, item.offer_id = link, offer.id
        if candidate.affiliate_url != link:
            candidate.affiliate_generated_at = None
            candidate.affiliate_registered_at = datetime.now(UTC)
        candidate.affiliate_url = link
        if candidate.status not in (CandidateStatus.queued, CandidateStatus.published):
            candidate.status = CandidateStatus.approved
        candidate.reviewed_at = datetime.now(UTC)
        candidate.message_text = offer.generated_text
    batch.status, batch.input_digest, batch.completed_at = "completed", digest, datetime.now(UTC)
    await session.flush()
    batches = (
        await session.scalars(
            select(AffiliateBatch).where(AffiliateBatch.selection_id == selection.id)
        )
    ).all()
    if all(row.status == "completed" for row in batches):
        selection.status = "completed"
    return batch
