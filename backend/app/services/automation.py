import hashlib
import logging
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_token
from app.db.base import (
    AutomationSettings,
    CandidateStatus,
    LinkImportBatch,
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
    WhatsAppDestination,
    WhatsAppPublication,
)
from app.services.affiliate_lifetime import EXPIRED_MESSAGE, lifetime
from app.services.automation_destinations import selected_destinations
from app.services.commissions import estimate_commission
from app.services.copy import CopyGenerator, shein_promotion_copy
from app.services.marketplaces import MarketplaceError, NormalizedProduct, provider_for
from app.services.mining_policy import mining_exclusion
from app.services.publication_planning import PublicationPolicy, queue_order_key, random_slot
from app.services.telegram import TelegramDeliveryUnknown, TelegramError, TelegramService

copy_generator = CopyGenerator()
telegram = TelegramService()

ACCESSORY_TERMS = (
    "película", "pelicula", "capa", "case", "carregador", "cabo", "suporte",
    "adaptador", "protetor", "capinha", "peça", "peca", "display", "tela",
)
POPULAR_PRODUCT_GROUPS = (
    ("iphone", "smartphone", "notebook"),
    ("playstation 5", "xbox series", "nintendo switch"),
    ("smart tv", "robô aspirador"),
    ("air fryer",),
    ("esteira ergométrica", "bicicleta ergométrica", "halteres"),
)


def is_accessory(product: NormalizedProduct, search_term: str | None) -> bool:
    if not search_term:
        return False
    normalized_search = search_term.casefold()
    if any(term in normalized_search for term in ACCESSORY_TERMS):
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
        title=product.title, category=product.category_name, price=product.price, marketplace=product.marketplace,
        original_price=product.original_price, discount_percentage=product.discount_percentage,
        installments=None, installment_value=None, product_url=product.product_url,
    )
    return copy_generator.generate(value, affiliate_url)


def diverse_search_keywords(scan_number: int, limit: int) -> list[list[str]]:
    count = min(max(limit, 1), len(POPULAR_PRODUCT_GROUPS))
    return [[group[(scan_number + index - 1) % len(group)]]
            for index, group in enumerate(POPULAR_PRODUCT_GROUPS[:count])]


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
    run_id, rule_id, user_id = run.id, rule.id, rule.user_id
    run_interval = rule.run_every_minutes
    scan_warnings = []
    try:
        provider = provider_for(rule.marketplace)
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
        requested_limit = min(max(limit, 1), 200)
        start_page = ((scan_number or 1) - 1) % 10 + 1
        if (effective_rule.search_term or filters.get("product_cat_id")) and filters.get("sort_by", "relevance") == "relevance":
            start_page = 1
        automatic_category = (
            str(effective_rule.categories[0])
            if rule.marketplace == "shopee"
            and effective_rule.categories
            and not str(effective_rule.categories[0]).isdigit()
            else None
        )
        category_name_filter = filters.get("category_name") or automatic_category
        provider_keywords = list(filters.get("search_keywords", effective_rule.required_keywords))
        if automatic_category and automatic_category not in provider_keywords:
            provider_keywords.append(automatic_category)
        diversify_search = (
            rule.marketplace == "shopee"
            and not provider_keywords
            and not effective_rule.search_term
            and (
                filters.get("search_mode", "automatic") == "automatic"
                or filters.get("category_mode") == "random"
            )
        )
        keyword_searches = (
            diverse_search_keywords(scan_number or 1, requested_limit)
            if diversify_search else [provider_keywords]
        )
        query_limit = (requested_limit + len(keyword_searches) - 1) // len(keyword_searches)
        page_size = min(max(query_limit, 1), 50)
        pages = (query_limit + page_size - 1) // page_size
        sort_by = filters.get("sort_by", "relevance")
        shopee_list_type = 2 if sort_by == "featured" else 0
        shopee_sort_type = 2 if sort_by in {"popular", "sales"} else 1
        result_sets: list[list[NormalizedProduct]] = []
        for keywords in keyword_searches:
            results: list[NormalizedProduct] = []
            if (
                rule.marketplace == "shopee"
                and filters.get("prefer_key_sellers")
                and sort_by != "relevance"
            ):
                try:
                    results.extend(await provider.search_offers(
                        {
                            "required_keywords": keywords,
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
                            "list_type": shopee_list_type,
                            "sort_type": shopee_sort_type,
                        },
                        "",
                    ))
                except MarketplaceError as exc:
                    warning = (
                        "A busca preferencial por vendedores qualificados falhou; "
                        f"a busca normal foi mantida. Motivo: {exc}"
                    )
                    scan_warnings.append(warning)
                    logging.warning("Shopee preferred-seller search failed: %s", exc)
            for page_offset in range(pages):
                batch = await provider.search_offers(
                    {
                        "categories": effective_rule.categories,
                        "required_keywords": keywords,
                        "shop_id": filters.get("shop_id"),
                        "product_cat_id": filters.get("product_cat_id"),
                        "catalog_fallback_unfiltered": diversify_search,
                        "limit": page_size,
                        "page": start_page + page_offset,
                        "list_type": shopee_list_type,
                        "sort_type": shopee_sort_type if sort_by in {"relevance", "popular", "sales", "featured", "recent"} else 5,
                    },
                    "",
                )
                results.extend(batch)
                if diversify_search and getattr(provider, "_keyword_unavailable", False) is True:
                    # Rotation terms are suggestions, not user filters. When Shopee's
                    # search fails, mine the general catalog rather than intersecting
                    # five unrelated terms against the same tiny cached page.
                    results = []
                    for catalog_offset in range((requested_limit + 49) // 50):
                        catalog_batch = await provider.search_offers({
                            "limit": 50, "page": start_page + catalog_offset,
                            "list_type": shopee_list_type, "sort_type": shopee_sort_type,
                            "shop_id": filters.get("shop_id"),
                            "product_cat_id": filters.get("product_cat_id"),
                        }, "")
                        results.extend(catalog_batch)
                        if len(catalog_batch) < 50:
                            break
                    break
                if len(batch) < page_size:
                    break
            result_sets.append(results)
            if diversify_search and getattr(provider, "_keyword_unavailable", False) is True:
                scan_warnings.append("A mineração automática usou o catálogo geral, mantendo o bloqueio de alimentos comuns, permitindo suplementos de academia e exigindo no mínimo 100 vendas por produto.")
                break
        products: list[NormalizedProduct] = []
        seen: set[str] = set()
        for result_index in range(max((len(results) for results in result_sets), default=0)):
            for results in result_sets:
                if result_index < len(results):
                    product = results[result_index]
                    if product.external_id not in seen:
                        seen.add(product.external_id)
                        products.append(product)
        if rule.marketplace == "shopee" and category_name_filter:
            product_cat_id = filters.get("product_cat_id")
            if product_cat_id:
                products = [
                    product for product in products if str(product_cat_id) in product.category_ids
                ]
                for product in products:
                    product.category_id = str(product_cat_id)
                    product.category_name = category_name_filter
        discount_mode = filters.get("discount_mode", "all")
        if discount_mode == "with_discount":
            products = [product for product in products if (product.discount_percentage or 0) > 0]
        elif discount_mode == "without_discount":
            products = [product for product in products if (product.discount_percentage or 0) == 0]
        sorters = {
            "sales": lambda item: item.sales_count or 0,
            "commission": estimated_return,
            "rating": lambda item: item.rating or Decimal(0),
            "discount": lambda item: item.discount_percentage or 0,
            "price_asc": lambda item: item.price,
        }
        # Em relevância, mantenha exatamente a ordem retornada pela Shopee.
        # Os demais modos continuam sendo ordenações explícitas do usuário.
        if sort_by == "recent":
            products.sort(
                key=lambda item: item.offer_start_at or datetime.min.replace(tzinfo=UTC),
                reverse=True,
            )
        elif sort_by in sorters and sort_by != "sales":
            products.sort(key=sorters[sort_by], reverse=sort_by != "price_asc")
        products = products[:limit]
        automation_settings = (await session.execute(select(AutomationSettings).where(
            AutomationSettings.user_id == rule.user_id))).scalar_one_or_none()
        delivery_mode = (rule.filters or {}).get("delivery_mode")
        force_review = force_review or delivery_mode == "review"
        accepted_count = 0
        rejection_reasons: Counter[str] = Counter()
        candidate_ids: list[str] = []
        acceptance_rule = effective_rule
        if rule.marketplace == "shopee":
            # Search controls still locate products; they are not acceptance gates.
            acceptance_rule = SimpleNamespace(**{
                **vars(effective_rule), "minimum_discount": 0, "minimum_rating": None,
                "minimum_price": None, "maximum_price": None, "minimum_sales": 100,
                "categories": [], "store": None,
            })
        for marketplace_rank, product in enumerate(products, start=1):
            exclusion = mining_exclusion(product)
            if exclusion:
                rejection_reasons[exclusion] += 1
                continue
            score, details, accepted = score_product(product, acceptance_rule)
            details["marketplace_rank"] = marketplace_rank
            if not accepted or (
                not force_review
                and automation_settings
                and score < automation_settings.minimum_offer_score
            ):
                if details["blocked_keywords"]:
                    rejection_reasons["Termo bloqueado"] += 1
                elif details["missing_keywords"]:
                    rejection_reasons["Não corresponde à busca"] += 1
                elif (product.sales_count or 0) < acceptance_rule.minimum_sales:
                    rejection_reasons["Poucas vendas"] += 1
                elif acceptance_rule.minimum_rating is not None and (
                    product.rating or Decimal(0)
                ) < acceptance_rule.minimum_rating:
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
            minimum_commission_rate = filters.get("minimum_commission_rate") if rule.marketplace != "shopee" else None
            minimum_commission_value = filters.get("minimum_commission_value") if rule.marketplace != "shopee" else None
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
            ).with_for_update())).scalar_one_or_none()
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
                # CSV imports belong to manual review, including explicit rejections.
                if (candidate.discovery_metadata or {}).get("source") == "shopee_csv":
                    continue
                if candidate.affiliate_url:
                    values.pop("affiliate_url", None)
                    values["message_text"] = candidate.message_text
                if values.get("affiliate_url") and not candidate.affiliate_url:
                    candidate.affiliate_registered_at = datetime.now(UTC)
                for key, value in values.items():
                    setattr(candidate, key, value)
                if candidate.status != CandidateStatus.pending_review:
                    if not (
                        automation_settings
                        and automation_settings.operation_mode == OperationMode.automatic
                        and (rule.destination_ids or rule.destination_id)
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
                            Publication.destination_id.in_(
                                rule.destination_ids or [rule.destination_id]
                            ),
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
                and (delivery_mode == "direct" or (
                    delivery_mode is None and automation_settings
                    and automation_settings.operation_mode == OperationMode.automatic
                ))
                and candidate.status == CandidateStatus.pending_review
                and candidate.affiliate_url
                and (rule.destination_ids or rule.destination_id)
            ):
                await session.flush()
                await promote_candidate(session, candidate, require_automatic=delivery_mode != "direct")
                if candidate.status == CandidateStatus.queued:
                    session.add(SystemEvent(
                        user_id=rule.user_id,
                        code="OFFER_AUTO_APPROVED",
                        message="Oferta autoaprovada e adicionada à fila",
                        details={
                            "candidate_id": str(candidate.id),
                            "external_id": candidate.external_id,
                            "marketplace": candidate.marketplace,
                            "destination_ids": rule.destination_ids or [str(rule.destination_id)],
                            "score": score,
                        },
                    ))
        rule.last_run_at = datetime.now(UTC)
        rule.next_run_at = rule.last_run_at + timedelta(minutes=rule.run_every_minutes)
        run.status, run.items_found, run.items_accepted = ScanStatus.completed, len(products), accepted_count
        run.candidate_ids = candidate_ids
        provider_warnings = getattr(provider, "warnings", [])
        if isinstance(provider_warnings, list):
            scan_warnings.extend(provider_warnings)
        run.warnings = list(dict.fromkeys(scan_warnings))
        run.finished_at = datetime.now(UTC)
        session.add(SystemEvent(user_id=rule.user_id, code="SCAN_COMPLETED",
            message=f"Busca da {rule.marketplace} concluída",
            details={"rule_id": str(rule.id), "found": len(products), "accepted": accepted_count,
                     "rejections": dict(rejection_reasons)}))
        await session.commit()
        return run
    except Exception as exc:
        await session.rollback()
        logging.exception("Failed to scan marketplace rule %s", rule_id)
        failed_run = await session.get(ScanRun, run_id)
        failed_rule = await session.get(MiningRule, rule_id)
        if failed_run is None or failed_rule is None:
            raise RuntimeError("Não foi possível registrar a falha da mineração.") from exc
        failed_run.status = ScanStatus.failed
        failed_run.error_message = str(exc)
        failed_run.finished_at = datetime.now(UTC)
        failed_rule.next_run_at = datetime.now(UTC) + timedelta(minutes=run_interval)
        session.add(SystemEvent(user_id=user_id, severity="error", code="SCAN_FAILED",
            message="Falha ao minerar ofertas", details={"rule_id": str(rule_id), "error": str(exc)}))
        await session.commit()
        return failed_run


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
        .where(MiningRule.marketplace == "shopee", MiningRule.enabled.is_(True),
               (MiningRule.next_run_at.is_(None)) | (MiningRule.next_run_at <= now))
    )).all()
    for rule in rules:
        settings = next((row for row in heartbeat_settings if row.user_id == rule.user_id), None)
        if not (rule.filters or {}).get("mining_enabled", bool(settings and settings.enabled)):
            continue
        run = await scan_rule(session, rule)
        if (rule.filters or {}).get("delivery_mode") == "direct":
            for identity in getattr(run, "candidate_ids", []):
                await process_publication_queue(session, user_id=rule.user_id,
                                                candidate_id=UUID(str(identity)), force=True)
    await process_publication_queue(session)
    return len(rules)


async def enqueue_approved_candidate(
    session: AsyncSession, candidate: ProductCandidate, offer: Offer, *,
    require_automatic: bool = True, destination_ids: list | None = None,
) -> list[PublicationQueue]:
    settings = (await session.execute(select(AutomationSettings).where(
        AutomationSettings.user_id == candidate.user_id))).scalar_one_or_none()
    rule = await session.get(MiningRule, candidate.source_rule_id) if candidate.source_rule_id else None
    if require_automatic and (
        not settings
        or not settings.enabled
        or settings.operation_mode != OperationMode.automatic
    ):
        return []
    selected_ids = destination_ids
    if selected_ids is None and rule:
        selected_ids = list(rule.destination_ids or [])
        if not selected_ids and rule.destination_id:
            selected_ids = [rule.destination_id]
    if not selected_ids:
        return []
    selected_ids = [UUID(str(identity)) for identity in selected_ids]
    destinations = await selected_destinations(session, candidate.user_id, selected_ids)
    if not candidate.affiliate_url or not destinations:
        return []
    settings = (await session.execute(select(AutomationSettings).where(
        AutomationSettings.user_id == candidate.user_id
    ))).scalar_one_or_none()
    cutoff = datetime.now(UTC) - timedelta(days=settings.repeat_block_days if settings else 30)
    queues = []
    for destination in destinations:
        if isinstance(destination, WhatsAppDestination):
            existing = await session.scalar(select(WhatsAppPublication).join(
                Offer, Offer.id == WhatsAppPublication.offer_id).where(
                WhatsAppPublication.user_id == candidate.user_id,
                WhatsAppPublication.group_id == destination.group_id,
                Offer.product_id == offer.product_id,
                WhatsAppPublication.status.in_(["pending", "processing", "sent"]),
                WhatsAppPublication.created_at >= cutoff,
            ).limit(1))
            if existing:
                queues.append(existing)
                continue
            queue = WhatsAppPublication(user_id=candidate.user_id, account_id=destination.account_id,
                destination_id=destination.id, group_id=destination.group_id, offer_id=offer.id,
                candidate_id=candidate.id, request_key=str(offer.id),
                text=offer.edited_text or offer.generated_text, scheduled_for=datetime.now(UTC))
            session.add(queue)
            queues.append(queue)
            continue
        existing = (await session.execute(
            select(PublicationQueue)
            .join(ProductCandidate, ProductCandidate.id == PublicationQueue.candidate_id)
            .where(
                PublicationQueue.user_id == candidate.user_id,
                PublicationQueue.destination_id == destination.id,
                ProductCandidate.marketplace == candidate.marketplace,
                ProductCandidate.external_id == candidate.external_id,
            )
            .order_by(PublicationQueue.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        if existing and (existing.status in (QueueStatus.pending, QueueStatus.processing)
                         or existing.created_at >= cutoff):
            queues.append(existing)
            continue
        key = hashlib.sha256(
            f"{candidate.user_id}:{destination.id}:{candidate.marketplace}:"
            f"{candidate.external_id}:{datetime.now(UTC).isoformat()}".encode()
        ).hexdigest()
        queue = PublicationQueue(
            user_id=candidate.user_id, candidate_id=candidate.id, offer_id=offer.id,
            bot_id=destination.bot_id, destination_id=destination.id,
            idempotency_key=key, available_at=datetime.now(UTC), status=QueueStatus.pending,
        )
        session.add(queue)
        queues.append(queue)
    if queues:
        candidate.status = CandidateStatus.queued
    return queues


async def promote_candidate(
    session: AsyncSession,
    candidate: ProductCandidate,
    *,
    message_text: str | None = None,
    affiliate_url: str | None = None,
    require_automatic: bool = False,
    destination_ids: list | None = None,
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
        user_id=candidate.user_id,
        product_id=product.id, affiliate_url=link,
        affiliate_generated_at=candidate.affiliate_generated_at if link == candidate.affiliate_url else None,
        affiliate_registered_at=(candidate.affiliate_registered_at or candidate.created_at) if link == candidate.affiliate_url else datetime.now(UTC),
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
    if candidate.marketplace == "shein":
        offer.generated_text = shein_promotion_copy(offer.generated_text, candidate.discount_percentage)
    candidate.affiliate_url = link
    candidate.status = CandidateStatus.approved
    candidate.reviewed_at = datetime.now(UTC)
    session.add(offer)
    await session.flush()
    await enqueue_approved_candidate(
        session, candidate, offer, require_automatic=require_automatic,
        destination_ids=destination_ids,
    )
    return offer


async def process_publication_queue(
    session: AsyncSession,
    *,
    candidate_id=None,
    user_id=None,
    source_rule_id=None,
    link_batch_id=None,
    queue_ids=None,
    force: bool = False,
    limit: int = 20,
) -> int:
    now = datetime.now(UTC)
    query = select(PublicationQueue).where(
        PublicationQueue.status == QueueStatus.pending,
        PublicationQueue.available_at <= now,
    )
    if link_batch_id is not None:
        query = query.where(PublicationQueue.link_batch_id == link_batch_id)
    elif force or source_rule_id is not None:
        # Scheduled mining runs must never release a paused affiliate batch.
        query = query.where(PublicationQueue.link_batch_id.is_(None))
    else:
        query = query.where(
            and_(
                PublicationQueue.link_batch_id.is_(None),
                PublicationQueue.user_id.in_(select(AutomationSettings.user_id).where(
                    AutomationSettings.enabled.is_(True),
                    AutomationSettings.scheduled_send_enabled.is_(False),
                )),
            )
            | PublicationQueue.link_batch_id.in_(
                select(LinkImportBatch.id).where(LinkImportBatch.enabled.is_(True))
            )
        )
    if queue_ids is not None:
        query = query.where(PublicationQueue.id.in_(queue_ids))
    if candidate_id is not None:
        query = query.where(PublicationQueue.candidate_id == candidate_id)
    if user_id is not None:
        query = query.where(PublicationQueue.user_id == user_id)
    if source_rule_id is not None:
        query = query.join(
            ProductCandidate, ProductCandidate.id == PublicationQueue.candidate_id
        ).where(ProductCandidate.source_rule_id == source_rule_id)
    preference = case((Product.marketplace == AutomationSettings.publication_policy["preferred_marketplace"].as_string(), 1), else_=0)
    query = query.join(Offer, Offer.id == PublicationQueue.offer_id).join(Product, Product.id == Offer.product_id).outerjoin(
        AutomationSettings, AutomationSettings.user_id == PublicationQueue.user_id)
    rows = (await session.execute(
        query.add_columns(
            Offer.price_snapshot,
            Product.title,
            Product.category,
            Product.marketplace,
            AutomationSettings.publication_policy,
        )
        .order_by(
            PublicationQueue.priority.desc(),
            preference.desc(),
            PublicationQueue.available_at,
            PublicationQueue.created_at,
        )
        .limit(1000)
    )).all()
    grouped = defaultdict(list)
    for row in rows:
        item, price, title, category, marketplace, raw_policy = row
        raw_policy = raw_policy or {}
        preferred = raw_policy.get("preferred_marketplace", "none") == marketplace
        group = (item.user_id, item.priority, preferred)
        order = raw_policy.get("queue_order", "fifo")
        grouped[group].append((
            queue_order_key(order, price, title, item.id, category or "", raw_policy.get("queue_random_seed", "")),
            item.available_at,
            item.created_at,
            item.id,
        ))
    rank_by_id = {}
    for ranked in grouped.values():
        for rank, (_, _, _, identity) in enumerate(sorted(ranked)):
            rank_by_id[identity] = rank
    rows.sort(key=lambda row: (
        -row[0].priority,
        -int((row[5] or {}).get("preferred_marketplace", "none") == row[4]),
        rank_by_id[row[0].id],
        row[0].available_at,
        row[0].created_at,
    ))
    sent = 0
    for initial, _, _, _, _, _ in rows:
        if sent >= min(max(limit, 1), 50):
            break
        # Earlier iterations commit; reacquire each row before sending it.
        item = await session.scalar(select(PublicationQueue).where(
            PublicationQueue.id == initial.id,
            PublicationQueue.status == QueueStatus.pending,
            PublicationQueue.available_at <= datetime.now(UTC),
        ).with_for_update(skip_locked=True).execution_options(populate_existing=True))
        if item is None:
            continue
        # Serialize rate-limit checks for the same bot across concurrent workers.
        if session.get_bind().dialect.name == "postgresql":
            bot_lock = int.from_bytes(hashlib.sha256(f"queue-bot:{item.bot_id}".encode()).digest()[:8], "big", signed=True)
            await session.execute(text("select pg_advisory_xact_lock(:key)"), {"key": bot_lock})
        now = datetime.now(UTC)
        in_flight = await session.scalar(select(PublicationQueue.id).where(
            PublicationQueue.bot_id == item.bot_id,
            PublicationQueue.status == QueueStatus.processing,
            or_(PublicationQueue.locked_at.is_(None),
                PublicationQueue.locked_at > now - timedelta(minutes=5)),
        ).limit(1))
        if in_flight:
            item.last_error = "Aguardando a confirmação de outro envio deste bot. Confira os itens em andamento."
            await session.commit()
            continue
        if item.link_batch_id:
            settings = await session.scalar(select(LinkImportBatch).where(
                LinkImportBatch.id == item.link_batch_id,
                LinkImportBatch.user_id == item.user_id,
            ).execution_options(populate_existing=True))
        else:
            settings = (await session.execute(select(AutomationSettings).where(
                AutomationSettings.user_id == item.user_id))).scalar_one_or_none()
        local_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        local_minute = local_now.hour * 60 + local_now.minute
        global_settings = settings if not item.link_batch_id else await session.scalar(select(AutomationSettings).where(
            AutomationSettings.user_id == item.user_id))
        policy = PublicationPolicy.model_validate(global_settings.publication_policy or {}) if global_settings else PublicationPolicy()
        expires = item.expires_at.replace(tzinfo=UTC) if item.expires_at and item.expires_at.tzinfo is None else item.expires_at
        created = item.created_at.replace(tzinfo=UTC) if item.created_at.tzinfo is None else item.created_at
        if (expires and expires <= now) or (not force and policy.max_queue_age_hours and now >= created + timedelta(hours=policy.max_queue_age_hours)):
            item.status, item.last_error = QueueStatus.cancelled, "Prazo de permanência na fila encerrado. Revise a oferta antes de reenviar."
            await session.commit()
            continue
        allowed = force or bool(
            settings and settings.enabled and not getattr(settings, "scheduled_send_enabled", False)
        )
        if not force and local_now.weekday() not in policy.allowed_weekdays:
            allowed = False
        if not force and allowed and not settings.run_all_day:
            if settings.allowed_start_minute <= settings.allowed_end_minute:
                allowed = settings.allowed_start_minute <= local_minute < settings.allowed_end_minute
            else:
                allowed = (local_minute >= settings.allowed_start_minute
                           or local_minute < settings.allowed_end_minute)
        if not allowed:
            await session.commit()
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
            from app.services.queue_diagnostics import aware
            slot = random_slot(policy, item.destination_id, now, aware(last_sent), aware(item.created_at), settings)
            if slot and slot > now:
                await session.commit()
                continue
            if last_sent:
                if last_sent.tzinfo is None:
                    last_sent = last_sent.replace(tzinfo=UTC)
                minimum = settings.minimum_interval_minutes
                maximum = max(minimum, settings.maximum_interval_minutes)
                interval = Random(
                    f"{item.destination_id}:{last_sent.isoformat()}"
                ).randint(minimum, maximum)
                if now < last_sent + timedelta(minutes=interval):
                    await session.commit()
                    continue
        since = now - timedelta(hours=1)
        hourly = await session.scalar(select(func.count(Publication.id)).where(
            Publication.bot_id == item.bot_id, Publication.status == PublicationStatus.sent,
            Publication.sent_at >= since))
        if not force and (hourly or 0) >= settings.hourly_limit:
            await session.commit()
            continue
        if not force and policy.daily_limit:
            day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
            daily = await session.scalar(select(func.count(Publication.id)).where(
                Publication.bot_id == item.bot_id, Publication.status == PublicationStatus.sent,
                Publication.sent_at >= day_start))
            if (daily or 0) >= policy.daily_limit:
                await session.commit()
                continue
        bot, dest, offer = await session.get(TelegramBot, item.bot_id), await session.get(
            TelegramDestination, item.destination_id), await session.get(Offer, item.offer_id)
        if not bot or not dest or not offer or not bot.active or not dest.active or not dest.bot_can_post:
            item.status, item.last_error = QueueStatus.failed, "Bot, destino ou oferta indisponível."
            continue
        product = await session.get(Product, offer.product_id)
        if product and lifetime(offer, product.marketplace)["affiliate_expired"]:
            item.last_error = EXPIRED_MESSAGE
            await session.commit()
            continue
        if product and session.get_bind().dialect.name == "postgresql":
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
            item.last_error = "Produto já publicado neste destino durante o período de bloqueio; envio não repetido."
            candidate = await session.get(ProductCandidate, item.candidate_id) if item.candidate_id else None
            if candidate:
                candidate.status = CandidateStatus.published
            await session.commit()
            continue
        try:
            token = decrypt_token(bot.token_encrypted)
        except ValueError:
            item.status, item.last_error = QueueStatus.failed, "Não foi possível ler o token do bot. Revise sua configuração."
            await session.commit()
            continue
        publication = Publication(offer_id=offer.id, bot_id=bot.id, destination_id=dest.id,
            text=offer.edited_text or offer.generated_text, status=PublicationStatus.sending)
        session.add(publication)
        item.status, item.attempts, item.locked_at = QueueStatus.processing, item.attempts + 1, now
        item.last_error = "Envio iniciado. Se não houver confirmação, confira o canal antes de liberar uma nova tentativa."
        # Persist the claim before the external side effect. A crash must not
        # restore a pending item that Telegram may already have received.
        await session.commit()
        try:
            await session.refresh(item, with_for_update=True)
            if item.status != QueueStatus.processing:
                await session.commit()
                continue
            publication.telegram_message_id = await telegram.send(
                token, dest.chat_id, publication.text,
                product.image_url if product else None,
            )
            publication.status, publication.sent_at = PublicationStatus.sent, datetime.now(UTC)
            item.status = QueueStatus.completed
            item.last_error = None
            candidate = await session.get(ProductCandidate, item.candidate_id) if item.candidate_id else None
            if candidate:
                candidate.status = CandidateStatus.published
            sent += 1
        except TelegramDeliveryUnknown as exc:
            publication.error_message = str(exc)
            item.last_error = str(exc)
        except TelegramError as exc:
            publication.status, publication.error_message = PublicationStatus.failed, str(exc)
            item.last_error = str(exc)
            item.status = QueueStatus.failed if item.attempts >= item.maximum_attempts else QueueStatus.pending
            item.available_at = datetime.now(UTC) + timedelta(minutes=2**item.attempts)
            session.add(SystemEvent(user_id=item.user_id, severity="error",
                code="TELEGRAM_PUBLICATION_FAILED", message="Falha ao publicar no Telegram",
                details={"destination_id": str(item.destination_id), "error": str(exc)}))
        except Exception:
            logging.exception("publication_delivery_unknown", extra={"queue_id": str(item.id)})
            publication.error_message = "Resultado do envio desconhecido. Confira o canal."
            item.last_error = publication.error_message
        await session.commit()
    await session.commit()
    return sent
