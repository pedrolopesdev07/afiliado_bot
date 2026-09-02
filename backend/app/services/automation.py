import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_token
from app.db.base import (
    AutomationSettings,
    CandidateStatus,
    MiningRule,
    Offer,
    OfferStatus,
    OperationMode,
    Product,
    ProductCandidate,
    Publication,
    PublicationQueue,
    PublicationStatus,
    QueueStatus,
    ScanRun,
    ScanStatus,
    SystemEvent,
    TelegramBot,
    TelegramDestination,
)
from app.services.commissions import estimate_commission
from app.services.copy import CopyGenerator
from app.services.marketplaces import NormalizedProduct, provider_for
from app.services.mercado_livre_auth import access_token_for
from app.services.telegram import TelegramError, TelegramService

copy_generator = CopyGenerator()
telegram = TelegramService()


def score_product(product: NormalizedProduct, rule: MiningRule) -> tuple[int, dict, bool]:
    title = product.title.casefold()
    blocked = [word for word in rule.blocked_keywords if word.casefold() in title]
    missing = [word for word in rule.required_keywords if word.casefold() not in title]
    discount = product.discount_percentage or 0
    commission_rate = product.commission_rate or Decimal(0)
    details = {
        "discount": min(60, discount * 2),
        "commission": min(60, int(commission_rate * 2)),
        "sales": 15 if (product.sales_count or 0) >= max(100, rule.minimum_sales) else 0,
        "rating": 10 if product.rating and product.rating >= 4.5 else 0,
        "blocked_keywords": blocked,
        "missing_keywords": missing,
    }
    score = min(
        100,
        details["discount"] + details["commission"] + details["sales"] + details["rating"],
    )
    accepted = not blocked and not missing and discount >= rule.minimum_discount
    if rule.minimum_price is not None:
        accepted = accepted and product.price >= rule.minimum_price
    if rule.maximum_price is not None:
        accepted = accepted and product.price <= rule.maximum_price
    if rule.minimum_sales:
        accepted = accepted and (product.sales_count or 0) >= rule.minimum_sales
    minimum_rating = getattr(rule, "minimum_rating", None)
    if minimum_rating is not None:
        accepted = accepted and (product.rating or Decimal(0)) >= minimum_rating
    return score, details, accepted


def message_for(product: NormalizedProduct, affiliate_url: str | None = None) -> str:
    value = SimpleNamespace(
        title=product.title, category=product.category_name, price=product.price,
        original_price=product.original_price, discount_percentage=product.discount_percentage,
        installments=None, installment_value=None, product_url=product.product_url,
    )
    return copy_generator.generate(value, affiliate_url)


async def scan_rule(
    session: AsyncSession,
    rule: MiningRule,
    *,
    limit: int = 50,
    force_review: bool = False,
) -> ScanRun:
    run = ScanRun(rule_id=rule.id, user_id=rule.user_id, status=ScanStatus.running)
    session.add(run)
    await session.commit()
    try:
        token = await access_token_for(session, rule.user_id) if rule.marketplace == "mercado_livre" else ""
        scan_number = await session.scalar(
            select(func.count()).select_from(ScanRun).where(ScanRun.rule_id == rule.id)
        )
        page = ((scan_number or 1) - 1) % 10 + 1
        products = await provider_for(rule.marketplace).search_offers(
            {
                "categories": rule.categories,
                "required_keywords": rule.required_keywords,
                "limit": min(max(limit, 1), 50),
                "page": page,
            },
            token,
        )
        automation_settings = (await session.execute(select(AutomationSettings).where(
            AutomationSettings.user_id == rule.user_id))).scalar_one_or_none()
        accepted_count = 0
        for product in products:
            score, details, accepted = score_product(product, rule)
            if not accepted or (automation_settings and score < automation_settings.minimum_offer_score):
                continue
            commission = (
                await estimate_commission(session, product.price, product.title, product.category_name)
                if product.marketplace == "mercado_livre" else None
            )
            candidate = (await session.execute(select(ProductCandidate).where(
                ProductCandidate.user_id == rule.user_id,
                ProductCandidate.marketplace == product.marketplace,
                ProductCandidate.external_id == product.external_id,
            ))).scalar_one_or_none()
            values = {
                "source_rule_id": rule.id, "title": product.title,
                "product_url": product.product_url, "image_url": product.image_url,
                "current_price": product.price, "original_price": product.original_price,
                "discount_percentage": product.discount_percentage,
                "sales_count": product.sales_count, "rating": product.rating,
                "stock_quantity": product.stock_quantity, "offer_score": score,
                "score_details": details, "last_seen_at": datetime.now(UTC),
                "message_text": message_for(product, product.affiliate_url),
                "affiliate_url": product.affiliate_url,
                "marketplace_category_id": product.category_id,
                "category_name": commission.category if commission else product.category_name,
                "direct_commission_rate": commission.direct_rate if commission else product.commission_rate,
                "indirect_commission_rate": commission.indirect_rate if commission else None,
                "coupon_commission_rate": commission.coupon_rate if commission else None,
                "estimated_direct_commission": commission.direct_value if commission else product.estimated_commission,
                "estimated_indirect_commission": commission.indirect_value if commission else None,
                "estimated_coupon_commission": commission.coupon_value if commission else None,
            }
            if candidate:
                for key, value in values.items():
                    setattr(candidate, key, value)
                if candidate.status != CandidateStatus.pending_review:
                    continue
            else:
                candidate = ProductCandidate(
                    user_id=rule.user_id, marketplace=product.marketplace,
                    external_id=product.external_id,
                    status=CandidateStatus.pending_review, **values,
                )
                session.add(candidate)
            accepted_count += 1
            if (
                not force_review
                and automation_settings
                and automation_settings.operation_mode == OperationMode.automatic
                and candidate.status == CandidateStatus.pending_review
                and candidate.affiliate_url
                and rule.bot_id
                and rule.destination_id
            ):
                await session.flush()
                await promote_candidate(session, candidate, require_automatic=True)
                if candidate.status == CandidateStatus.queued:
                    session.add(SystemEvent(
                        user_id=rule.user_id,
                        code="OFFER_AUTO_APPROVED",
                        message="Oferta autoaprovada e adicionada à fila",
                        details={
                            "candidate_id": str(candidate.id),
                            "external_id": candidate.external_id,
                            "marketplace": candidate.marketplace,
                            "destination_id": str(rule.destination_id),
                            "score": score,
                        },
                    ))
        rule.last_run_at = datetime.now(UTC)
        rule.next_run_at = rule.last_run_at + timedelta(minutes=rule.run_every_minutes)
        run.status, run.items_found, run.items_accepted = ScanStatus.completed, len(products), accepted_count
        run.finished_at = datetime.now(UTC)
        session.add(SystemEvent(user_id=rule.user_id, code="SCAN_COMPLETED",
            message=f"Busca da {rule.marketplace} concluída",
            details={"rule_id": str(rule.id), "found": len(products), "accepted": accepted_count}))
        await session.commit()
        return run
    except Exception as exc:
        await session.rollback()
        run = await session.get(ScanRun, run.id)
        run.status, run.error_message, run.finished_at = ScanStatus.failed, str(exc), datetime.now(UTC)
        rule = await session.get(MiningRule, rule.id)
        rule.next_run_at = datetime.now(UTC) + timedelta(minutes=rule.run_every_minutes)
        await session.commit()
        return run


async def scan_due_rules(session: AsyncSession) -> int:
    now = datetime.now(UTC)
    local_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    bulk_settings = (await session.scalars(select(AutomationSettings).where(
        AutomationSettings.bulk_enabled.is_(True),
        AutomationSettings.operation_mode == OperationMode.automatic,
    ))).all()
    for settings in bulk_settings:
        last_local = (
            settings.bulk_last_run_at.astimezone(ZoneInfo("America/Sao_Paulo"))
            if settings.bulk_last_run_at else None
        )
        scheduled_minutes = settings.bulk_hour * 60 + settings.bulk_minute
        current_minutes = local_now.hour * 60 + local_now.minute
        if (
            current_minutes < scheduled_minutes
            or (last_local and last_local.date() == local_now.date())
        ):
            continue
        settings.bulk_last_run_at = now
        await session.commit()
        bulk_rules = (await session.scalars(select(MiningRule).where(
            MiningRule.user_id == settings.user_id,
            MiningRule.enabled.is_(True),
        ).order_by(MiningRule.created_at))).all()
        remaining = settings.bulk_quantity
        for rule in bulk_rules:
            if remaining <= 0:
                break
            run = await scan_rule(session, rule, limit=min(remaining, 50))
            remaining -= run.items_accepted
        sent = await process_publication_queue(
            session, user_id=settings.user_id, force=True, limit=settings.bulk_quantity
        )
        session.add(SystemEvent(
            user_id=settings.user_id,
            code="BULK_PUBLICATION_COMPLETED",
            message="Lote diário de ofertas processado",
            details={"requested": settings.bulk_quantity, "sent": sent},
        ))
        await session.commit()
    rules = (await session.scalars(
        select(MiningRule).join(AutomationSettings, AutomationSettings.user_id == MiningRule.user_id)
        .where(MiningRule.enabled.is_(True), AutomationSettings.enabled.is_(True),
               (MiningRule.next_run_at.is_(None)) | (MiningRule.next_run_at <= now))
    )).all()
    for rule in rules:
        await scan_rule(session, rule)
    await process_publication_queue(session)
    return len(rules)


async def enqueue_approved_candidate(
    session: AsyncSession, candidate: ProductCandidate, offer: Offer, *, require_automatic: bool = True
) -> PublicationQueue | None:
    settings = (await session.execute(select(AutomationSettings).where(
        AutomationSettings.user_id == candidate.user_id))).scalar_one_or_none()
    rule = await session.get(MiningRule, candidate.source_rule_id) if candidate.source_rule_id else None
    if require_automatic and (
        not settings
        or not settings.enabled
        or settings.operation_mode != OperationMode.automatic
    ):
        return None
    bot_id = rule.bot_id if rule else None
    destination_id = rule.destination_id if rule else None
    if not require_automatic:
        destination = (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.user_id == candidate.user_id,
            TelegramDestination.active.is_(True),
            TelegramDestination.bot_can_post.is_(True),
        ).order_by(TelegramDestination.created_at))).first()
        bot_id = destination.bot_id if destination else None
        destination_id = destination.id if destination else None
    if not candidate.affiliate_url or not bot_id or not destination_id:
        return None
    key = hashlib.sha256(
        f"{candidate.user_id}:{destination_id}:{candidate.marketplace}:{candidate.external_id}".encode()
    ).hexdigest()
    existing = (await session.execute(
        select(PublicationQueue)
        .join(ProductCandidate, ProductCandidate.id == PublicationQueue.candidate_id)
        .where(
            PublicationQueue.user_id == candidate.user_id,
            PublicationQueue.destination_id == destination_id,
            ProductCandidate.marketplace == candidate.marketplace,
            ProductCandidate.external_id == candidate.external_id,
        )
        .order_by(PublicationQueue.created_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    if existing:
        candidate.status = (
            CandidateStatus.published
            if existing.status == QueueStatus.completed else CandidateStatus.queued
        )
        return existing
    queue = PublicationQueue(
        user_id=candidate.user_id, candidate_id=candidate.id, offer_id=offer.id,
        bot_id=bot_id, destination_id=destination_id,
        idempotency_key=key, available_at=datetime.now(UTC), status=QueueStatus.pending,
    )
    candidate.status = CandidateStatus.queued
    session.add(queue)
    return queue


async def promote_candidate(
    session: AsyncSession,
    candidate: ProductCandidate,
    *,
    message_text: str | None = None,
    affiliate_url: str | None = None,
    require_automatic: bool = False,
) -> Offer:
    """Create/update the product, snapshot an offer and enqueue it idempotently."""
    link = affiliate_url or candidate.affiliate_url
    product = (await session.execute(select(Product).where(
        Product.marketplace == candidate.marketplace,
        Product.external_id == candidate.external_id,
    ))).scalar_one_or_none()
    if product is None:
        product = Product(
            marketplace=candidate.marketplace, external_id=candidate.external_id,
            title=candidate.title, image_url=candidate.image_url,
            product_url=candidate.product_url, price=candidate.current_price,
            original_price=candidate.original_price,
            discount_percentage=candidate.discount_percentage,
            category=candidate.category_name, product_metadata={},
        )
        session.add(product)
        await session.flush()
    else:
        product.title, product.image_url = candidate.title, candidate.image_url
        product.product_url, product.price = candidate.product_url, candidate.current_price
        product.original_price = candidate.original_price
        product.discount_percentage = candidate.discount_percentage
        product.category = candidate.category_name

    offer = Offer(
        product_id=product.id, affiliate_url=link,
        price_snapshot=candidate.current_price,
        original_price_snapshot=candidate.original_price,
        discount_snapshot=candidate.discount_percentage,
        generated_text=message_text or candidate.message_text or message_for(
            NormalizedProduct(
                marketplace=candidate.marketplace, external_id=candidate.external_id,
                title=candidate.title, image_url=candidate.image_url,
                product_url=candidate.product_url, price=candidate.current_price,
                original_price=candidate.original_price,
                discount_percentage=candidate.discount_percentage,
                category_name=candidate.category_name,
            ), link
        ),
        status=OfferStatus.ready, commission_category=candidate.category_name,
        estimated_direct_commission=candidate.estimated_direct_commission,
        estimated_indirect_commission=candidate.estimated_indirect_commission,
        estimated_coupon_commission=candidate.estimated_coupon_commission,
    )
    candidate.affiliate_url = link
    candidate.status = CandidateStatus.approved
    candidate.reviewed_at = datetime.now(UTC)
    session.add(offer)
    await session.flush()
    await enqueue_approved_candidate(
        session, candidate, offer, require_automatic=require_automatic
    )
    return offer


async def process_publication_queue(
    session: AsyncSession,
    *,
    candidate_id=None,
    user_id=None,
    force: bool = False,
    limit: int = 20,
) -> int:
    now = datetime.now(UTC)
    query = select(PublicationQueue).where(
        PublicationQueue.status == QueueStatus.pending,
        PublicationQueue.available_at <= now,
    )
    if candidate_id is not None:
        query = query.where(PublicationQueue.candidate_id == candidate_id)
    if user_id is not None:
        query = query.where(PublicationQueue.user_id == user_id)
    items = (await session.scalars(
        query.order_by(PublicationQueue.priority.desc(), PublicationQueue.created_at)
        .limit(min(max(limit, 1), 50))
        .with_for_update(skip_locked=True)
    )).all()
    sent = 0
    for item in items:
        settings = (await session.execute(select(AutomationSettings).where(
            AutomationSettings.user_id == item.user_id))).scalar_one_or_none()
        local_hour = datetime.now(ZoneInfo("America/Sao_Paulo")).hour
        allowed = force or bool(settings and settings.enabled)
        if not force and allowed and settings.allowed_start_hour <= settings.allowed_end_hour:
            allowed = settings.allowed_start_hour <= local_hour < settings.allowed_end_hour
        elif not force and allowed:
            allowed = local_hour >= settings.allowed_start_hour or local_hour < settings.allowed_end_hour
        if not allowed:
            continue
        since = now - timedelta(hours=1)
        hourly = await session.scalar(select(func.count(Publication.id)).where(
            Publication.bot_id == item.bot_id, Publication.status == PublicationStatus.sent,
            Publication.sent_at >= since))
        if not force and (hourly or 0) >= settings.hourly_limit:
            continue
        bot, dest, offer = await session.get(TelegramBot, item.bot_id), await session.get(
            TelegramDestination, item.destination_id), await session.get(Offer, item.offer_id)
        if not bot or not dest or not offer or not bot.active or not dest.active or not dest.bot_can_post:
            item.status, item.last_error = QueueStatus.failed, "Bot, destino ou oferta indisponível."
            continue
        product = await session.get(Product, offer.product_id)
        if product:
            lock_material = (
                f"{item.destination_id}:{product.marketplace}:{product.external_id}".encode()
            )
            lock_key = int.from_bytes(
                hashlib.sha256(lock_material).digest()[:8], byteorder="big", signed=True
            )
            await session.execute(
                text("select pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key}
            )
        already_sent = await session.scalar(
            select(func.count(Publication.id))
            .join(Offer, Offer.id == Publication.offer_id)
            .join(Product, Product.id == Offer.product_id)
            .where(
                Publication.destination_id == item.destination_id,
                Publication.status == PublicationStatus.sent,
                Product.marketplace == product.marketplace,
                Product.external_id == product.external_id,
            )
        ) if product else 0
        if already_sent:
            item.status = QueueStatus.completed
            candidate = await session.get(ProductCandidate, item.candidate_id) if item.candidate_id else None
            if candidate:
                candidate.status = CandidateStatus.published
            await session.commit()
            continue
        publication = Publication(offer_id=offer.id, bot_id=bot.id, destination_id=dest.id,
            text=offer.edited_text or offer.generated_text, status=PublicationStatus.sending)
        session.add(publication)
        item.status, item.attempts, item.locked_at = QueueStatus.processing, item.attempts + 1, now
        await session.flush()
        try:
            publication.telegram_message_id = await telegram.send(
                decrypt_token(bot.token_encrypted), dest.chat_id, publication.text,
                product.image_url if product else None,
            )
            publication.status, publication.sent_at = PublicationStatus.sent, datetime.now(UTC)
            item.status = QueueStatus.completed
            candidate = await session.get(ProductCandidate, item.candidate_id) if item.candidate_id else None
            if candidate:
                candidate.status = CandidateStatus.published
            sent += 1
        except (TelegramError, ValueError) as exc:
            publication.status, publication.error_message = PublicationStatus.failed, str(exc)
            item.last_error = str(exc)
            item.status = QueueStatus.failed if item.attempts >= item.maximum_attempts else QueueStatus.pending
            item.available_at = datetime.now(UTC) + timedelta(minutes=2**item.attempts)
        await session.commit()
    await session.commit()
    return sent
