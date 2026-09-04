import hashlib
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_token
from app.db.base import (
    AutomationSettings,
    CandidateStatus,
    MarketplaceCategory,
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

ACCESSORY_TERMS = (
    "película", "pelicula", "capa", "case", "carregador", "cabo", "suporte",
    "adaptador", "protetor", "capinha", "peça", "peca", "display", "tela",
)
POPULAR_PRODUCT_TERMS = (
    "iphone", "smart tv", "playstation 5", "xbox series", "nintendo switch",
    "air fryer", "esteira ergométrica", "bicicleta ergométrica", "halteres",
    "notebook", "smartphone", "robô aspirador",
)


def is_accessory(product: NormalizedProduct, search_term: str | None) -> bool:
    if not search_term:
        return False
    title = product.title.casefold()
    return any(term in title for term in ACCESSORY_TERMS)


def estimated_return(product: NormalizedProduct) -> Decimal:
    if product.estimated_commission is not None:
        return product.estimated_commission
    if product.commission_rate is not None:
        return (product.price * product.commission_rate / Decimal(100)).quantize(Decimal("0.01"))
    return Decimal(0)


def score_product(product: NormalizedProduct, rule: MiningRule) -> tuple[int, dict, bool]:
    title = product.title.casefold()
    blocked = [word for word in rule.blocked_keywords if word.casefold() in title]
    missing = [word for word in rule.required_keywords if word.casefold() not in title]
    discount = product.discount_percentage or 0
    commission_rate = product.commission_rate or Decimal(0)
    search_term = getattr(rule, "search_term", None)
    exact_match = bool(search_term and search_term.casefold() in title)
    accessory = is_accessory(product, search_term)
    sales = product.sales_count or 0
    return_value = estimated_return(product)
    details = {
        "relevance": 40 if exact_match else 0,
        "main_product": -35 if accessory else (15 if search_term else 0),
        "key_seller": 15 if product.is_key_seller else 0,
        "discount": min(20, discount),
        "commission": min(8, int(commission_rate / 3)),
        "return_value": 20 if return_value >= 100 else (15 if return_value >= 50 else (
            10 if return_value >= 20 else (5 if return_value >= 10 else 0)
        )),
        "sales": 15 if sales >= 1000 else (10 if sales >= 100 else (5 if sales >= 10 else 0)),
        "rating": 10 if product.rating and product.rating >= 4.5 else 0,
        "blocked_keywords": blocked,
        "missing_keywords": missing,
    }
    score = max(0, min(
        100,
        details["relevance"] + details["main_product"] + details["key_seller"]
        + details["discount"] + details["commission"] + details["return_value"]
        + details["sales"] + details["rating"],
    ))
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
    categories = getattr(rule, "categories", []) or []
    if categories:
        category_text = (
            f"{product.category_id or ''} {product.category_name or ''} "
            f"{' '.join(product.category_ids)}"
        ).casefold()
        accepted = accepted and any(str(value).casefold() in category_text for value in categories)
    store = getattr(rule, "store", None)
    if store:
        store_text = f"{product.shop_id or ''} {product.shop_name or ''}".casefold()
        accepted = accepted and store.casefold() in store_text
    if getattr(rule, "only_main_product", False):
        accepted = accepted and not accessory
    details["is_accessory"] = accessory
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
    filters: dict | None = None,
) -> ScanRun:
    run = ScanRun(rule_id=rule.id, user_id=rule.user_id, status=ScanStatus.running)
    session.add(run)
    await session.commit()
    try:
        token = await access_token_for(session, rule.user_id) if rule.marketplace == "mercado_livre" else ""
        scan_number = await session.scalar(
            select(func.count()).select_from(ScanRun).where(ScanRun.rule_id == rule.id)
        )
        filters = filters if filters is not None else (rule.filters or {})
        effective_rule = SimpleNamespace(
            required_keywords=filters.get("required_keywords", rule.required_keywords),
            blocked_keywords=rule.blocked_keywords,
            minimum_discount=filters.get("minimum_discount", rule.minimum_discount),
            minimum_price=filters.get("minimum_price", rule.minimum_price),
            maximum_price=filters.get("maximum_price", rule.maximum_price),
            minimum_sales=filters.get("minimum_sales", rule.minimum_sales),
            minimum_rating=filters.get("minimum_rating", rule.minimum_rating),
            categories=filters.get("categories", rule.categories),
            store=filters.get("store"),
            search_term=filters.get("search_term"),
            only_main_product=filters.get("only_main_product", False),
        )
        start_page = ((scan_number or 1) - 1) % 10 + 1
        page_size = min(max(limit, 1), 50)
        pages = (min(max(limit, 1), 200) + page_size - 1) // page_size
        products: list[NormalizedProduct] = []
        seen: set[str] = set()
        automatic_category = (
            str(effective_rule.categories[0])
            if rule.marketplace == "shopee"
            and effective_rule.categories
            and not str(effective_rule.categories[0]).isdigit()
            else None
        )
        category_name_filter = filters.get("category_name") or automatic_category
        provider_keywords = list(filters.get("search_keywords", effective_rule.required_keywords))
        if filters.get("category_mode", "random") == "random" and not provider_keywords:
            keyword = POPULAR_PRODUCT_TERMS[((scan_number or 1) - 1) % len(POPULAR_PRODUCT_TERMS)]
            provider_keywords = [keyword]
            effective_rule.search_term = keyword
        if automatic_category and automatic_category not in provider_keywords:
            provider_keywords.append(automatic_category)
        if rule.marketplace == "shopee" and filters.get("prefer_key_sellers"):
            preferred = await provider_for(rule.marketplace).search_offers(
                {
                    "required_keywords": provider_keywords,
                    "shop_id": filters.get("shop_id"),
                    "product_cat_id": filters.get("product_cat_id") or (
                        effective_rule.categories[0]
                        if rule.marketplace == "shopee"
                        and effective_rule.categories
                        and str(effective_rule.categories[0]).isdigit()
                        else None
                    ),
                    "is_key_seller": True,
                    "limit": min(page_size, 20),
                    "page": 1,
                },
                token,
            )
            for product in preferred:
                seen.add(product.external_id)
                products.append(product)
        for page_offset in range(pages):
            batch = await provider_for(rule.marketplace).search_offers(
                {
                    "categories": (
                        effective_rule.categories
                        if rule.marketplace != "mercado_livre"
                        or all(str(value).upper().startswith("MLB") for value in effective_rule.categories)
                        else []
                    ),
                    "required_keywords": provider_keywords,
                    "shop_id": filters.get("shop_id"),
                    "product_cat_id": filters.get("product_cat_id"),
                    "limit": page_size,
                    "page": start_page + page_offset,
                },
                token,
            )
            for product in batch:
                if product.external_id not in seen:
                    seen.add(product.external_id)
                    products.append(product)
            if len(batch) < page_size:
                break
        if rule.marketplace == "shopee" and category_name_filter:
            product_cat_id = filters.get("product_cat_id")
            if not product_cat_id:
                roots = [product.category_ids[0] for product in products if product.category_ids]
                product_cat_id = Counter(roots).most_common(1)[0][0] if roots else None
                category = (await session.execute(select(MarketplaceCategory).where(
                    MarketplaceCategory.marketplace == "shopee",
                    MarketplaceCategory.name == category_name_filter,
                ))).scalar_one_or_none()
                if category and product_cat_id:
                    category.external_id = product_cat_id
                if automatic_category and product_cat_id:
                    rule.categories = [str(product_cat_id)]
            if product_cat_id:
                products = [
                    product for product in products if str(product_cat_id) in product.category_ids
                ]
                for product in products:
                    product.category_id = str(product_cat_id)
                    product.category_name = category_name_filter
        sort_by = filters.get("sort_by", "relevance")
        sorters = {
            "sales": lambda item: item.sales_count or 0,
            "commission": estimated_return,
            "rating": lambda item: item.rating or Decimal(0),
            "discount": lambda item: item.discount_percentage or 0,
            "price_asc": lambda item: item.price,
        }
        if sort_by == "relevance":
            products.sort(key=lambda item: score_product(item, effective_rule)[0], reverse=True)
        elif sort_by in sorters:
            products.sort(key=sorters[sort_by], reverse=sort_by != "price_asc")
        products = products[:limit]
        automation_settings = (await session.execute(select(AutomationSettings).where(
            AutomationSettings.user_id == rule.user_id))).scalar_one_or_none()
        accepted_count = 0
        rejection_reasons: Counter[str] = Counter()
        candidate_ids: list[str] = []
        for product in products:
            score, details, accepted = score_product(product, effective_rule)
            if not accepted or (
                not force_review
                and automation_settings
                and score < automation_settings.minimum_offer_score
            ):
                if details["blocked_keywords"]:
                    rejection_reasons["Termo bloqueado"] += 1
                elif details["missing_keywords"]:
                    rejection_reasons["Não corresponde à busca"] += 1
                elif (product.sales_count or 0) < effective_rule.minimum_sales:
                    rejection_reasons["Poucas vendas"] += 1
                elif effective_rule.minimum_rating is not None and (
                    product.rating or Decimal(0)
                ) < effective_rule.minimum_rating:
                    rejection_reasons["Avaliação baixa"] += 1
                elif score < (automation_settings.minimum_offer_score if automation_settings else 0):
                    rejection_reasons["Score de relevância baixo"] += 1
                else:
                    rejection_reasons["Fora dos filtros configurados"] += 1
                continue
            commission = (
                await estimate_commission(session, product.price, product.title, product.category_name)
                if product.marketplace == "mercado_livre" else None
            )
            commission_rate = commission.direct_rate if commission else product.commission_rate
            commission_value = commission.direct_value if commission else estimated_return(product)
            minimum_commission_rate = filters.get("minimum_commission_rate")
            minimum_commission_value = filters.get("minimum_commission_value")
            if minimum_commission_rate is not None and (
                commission_rate is None or commission_rate < minimum_commission_rate
            ):
                rejection_reasons["Comissão percentual baixa"] += 1
                continue
            if minimum_commission_value is not None and (
                commission_value is None or commission_value < minimum_commission_value
            ):
                rejection_reasons["Retorno estimado baixo"] += 1
                continue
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
                "estimated_direct_commission": commission_value,
                "estimated_indirect_commission": commission.indirect_value if commission else None,
                "estimated_coupon_commission": commission.coupon_value if commission else None,
            }
            if candidate:
                for key, value in values.items():
                    setattr(candidate, key, value)
                if candidate.status != CandidateStatus.pending_review:
                    if not (
                        automation_settings
                        and automation_settings.operation_mode == OperationMode.automatic
                        and rule.destination_id
                    ):
                        continue
                    active_queue = await session.scalar(
                        select(func.count(PublicationQueue.id)).where(
                            PublicationQueue.candidate_id == candidate.id,
                            PublicationQueue.status.in_((QueueStatus.pending, QueueStatus.processing)),
                        )
                    )
                    recent_publication = await session.scalar(
                        select(Publication.sent_at)
                        .join(PublicationQueue, PublicationQueue.offer_id == Publication.offer_id)
                        .where(
                            PublicationQueue.candidate_id == candidate.id,
                            Publication.destination_id == rule.destination_id,
                            Publication.status == PublicationStatus.sent,
                            Publication.sent_at >= datetime.now(UTC) - timedelta(
                                days=automation_settings.repeat_block_days
                            ),
                        )
                        .order_by(Publication.sent_at.desc()).limit(1)
                    )
                    if active_queue or recent_publication:
                        continue
                    candidate.status = CandidateStatus.pending_review
            else:
                candidate = ProductCandidate(
                    user_id=rule.user_id, marketplace=product.marketplace,
                    external_id=product.external_id,
                    status=CandidateStatus.pending_review, **values,
                )
                session.add(candidate)
            await session.flush()
            candidate_ids.append(str(candidate.id))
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
        run.candidate_ids = candidate_ids
        run.finished_at = datetime.now(UTC)
        session.add(SystemEvent(user_id=rule.user_id, code="SCAN_COMPLETED",
            message=f"Busca da {rule.marketplace} concluída",
            details={"rule_id": str(rule.id), "found": len(products), "accepted": accepted_count,
                     "rejections": dict(rejection_reasons)}))
        await session.commit()
        return run
    except Exception as exc:
        await session.rollback()
        run = await session.get(ScanRun, run.id)
        run.status, run.error_message, run.finished_at = ScanStatus.failed, str(exc), datetime.now(UTC)
        rule = await session.get(MiningRule, rule.id)
        rule.next_run_at = datetime.now(UTC) + timedelta(minutes=rule.run_every_minutes)
        session.add(SystemEvent(user_id=rule.user_id, severity="error", code="SCAN_FAILED",
            message="Falha ao minerar ofertas", details={"rule_id": str(rule.id), "error": str(exc)}))
        await session.commit()
        return run


async def scan_due_rules(session: AsyncSession) -> int:
    now = datetime.now(UTC)
    local_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    heartbeat_settings = (await session.scalars(select(AutomationSettings))).all()
    for settings in heartbeat_settings:
        settings.last_worker_heartbeat_at = now
        settings.last_scheduler_heartbeat_at = now
    await session.commit()
    scheduled_settings = (await session.scalars(select(AutomationSettings).where(
        AutomationSettings.scheduled_send_enabled.is_(True),
    ))).all()
    for settings in scheduled_settings:
        slots = list(settings.scheduled_slots or [])
        for index, slot in enumerate(slots):
            if not slot.get("active", True):
                continue
            scheduled_minutes = int(slot["hour"]) * 60 + int(slot["minute"])
            last_run = datetime.fromisoformat(slot["last_run_at"]) if slot.get("last_run_at") else None
            if (local_now.hour * 60 + local_now.minute < scheduled_minutes
                    or (last_run and last_run.astimezone(ZoneInfo("America/Sao_Paulo")).date()
                        == local_now.date())):
                continue
            sent = await process_publication_queue(
                session, user_id=settings.user_id, force=True,
                limit=int(slot["quantity"]), source_rule_id=slot.get("rule_id"),
            )
            slots[index] = {**slot, "last_run_at": now.isoformat()}
            settings.scheduled_slots = list(slots)
            settings.scheduled_send_last_run_at = now
            session.add(SystemEvent(user_id=settings.user_id,
                code="SCHEDULED_PUBLICATION_COMPLETED",
                message="Horário agendado processado",
                details={"schedule_id": slot["id"], "requested": slot["quantity"],
                         "sent": sent, "rule_id": slot.get("rule_id")}))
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
        f"{candidate.user_id}:{destination_id}:{candidate.marketplace}:"
        f"{candidate.external_id}:{datetime.now(UTC).isoformat()}".encode()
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
    settings = (await session.execute(select(AutomationSettings).where(
        AutomationSettings.user_id == candidate.user_id
    ))).scalar_one_or_none()
    cutoff = datetime.now(UTC) - timedelta(days=settings.repeat_block_days if settings else 30)
    if existing and (existing.status in (QueueStatus.pending, QueueStatus.processing)
                     or existing.created_at >= cutoff):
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
    source_rule_id=None,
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
    if source_rule_id is not None:
        query = query.join(
            ProductCandidate, ProductCandidate.id == PublicationQueue.candidate_id
        ).where(ProductCandidate.source_rule_id == source_rule_id)
    items = (await session.scalars(
        query.order_by(PublicationQueue.priority.desc(), PublicationQueue.created_at)
        .limit(min(max(limit, 1), 50))
        .with_for_update(skip_locked=True)
    )).all()
    sent = 0
    for item in items:
        settings = (await session.execute(select(AutomationSettings).where(
            AutomationSettings.user_id == item.user_id))).scalar_one_or_none()
        local_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        local_minute = local_now.hour * 60 + local_now.minute
        allowed = force or bool(
            settings and settings.enabled and not settings.scheduled_send_enabled
        )
        if not force and allowed and not settings.run_all_day:
            if settings.allowed_start_minute <= settings.allowed_end_minute:
                allowed = settings.allowed_start_minute <= local_minute < settings.allowed_end_minute
            else:
                allowed = (local_minute >= settings.allowed_start_minute
                           or local_minute < settings.allowed_end_minute)
        if not allowed:
            continue
        if not force:
            last_sent = await session.scalar(
                select(Publication.sent_at)
                .where(
                    Publication.destination_id == item.destination_id,
                    Publication.status == PublicationStatus.sent,
                    Publication.sent_at.is_not(None),
                )
                .order_by(Publication.sent_at.desc())
                .limit(1)
            )
            if last_sent:
                minimum = settings.minimum_interval_minutes
                maximum = max(minimum, settings.maximum_interval_minutes)
                interval = Random(
                    f"{item.destination_id}:{last_sent.isoformat()}"
                ).randint(minimum, maximum)
                if now < last_sent + timedelta(minutes=interval):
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
                Publication.sent_at >= now - timedelta(
                    days=settings.repeat_block_days if settings else 30
                ),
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
            session.add(SystemEvent(user_id=item.user_id, severity="error",
                code="TELEGRAM_PUBLICATION_FAILED", message="Falha ao publicar no Telegram",
                details={"destination_id": str(item.destination_id), "error": str(exc)}))
        await session.commit()
    await session.commit()
    return sent
