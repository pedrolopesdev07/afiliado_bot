from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.config import get_settings as app_settings
from app.db.base import (
    AutomationSettings,
    CandidateStatus,
    MarketplaceCategory,
    MiningRule,
    ProductCandidate,
    Publication,
    PublicationStatus,
    ScanRun,
    SystemEvent,
    TelegramDestination,
    User,
)
from app.db.session import get_session
from app.schemas import (
    AutomationSettingsIn,
    AutomationSettingsOut,
    CandidateApprove,
    CandidateBulkApprove,
    CandidateCreate,
    CandidateOut,
    CandidateReject,
    ContinuousAutomationIn,
    MarketplaceCategoryOut,
    MiningRuleIn,
    MiningRuleOut,
    MiningRunIn,
    OfferOut,
    ScheduledAutomationIn,
)
from app.services.affiliate_lifetime import AffiliateGeneratedAt
from app.services.automation import (
    message_for,
    process_publication_queue,
    promote_candidate,
    scan_rule,
)
from app.services.automation_destinations import selected_destinations
from app.services.commissions import estimate_commission
from app.services.marketplaces import NormalizedProduct
from app.services.publication_planning import plan_candidate_queue, resolve_plan
from app.services.shopee_categories import category_id

router = APIRouter()


class ShopeeLinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    generated_at: AffiliateGeneratedAt


@router.post("/marketplaces/shopee/import-link")
async def import_shopee_link(data: ShopeeLinkIn, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    from app.services.shopee_links import import_link
    return await import_link(session, user.id, data.url.strip(), data.generated_at)


@router.post("/marketplaces/shopee/complete-pending")
async def complete_shopee_pending(user: User = Depends(current_user),
                                  session: AsyncSession = Depends(get_session)):
    from app.services.shopee_csv import complete_pending

    return await complete_pending(session, user.id)


@router.post("/marketplaces/shopee/import-csv")
async def import_shopee_csv(
    request: Request,
    generated_at: AffiliateGeneratedAt,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    from app.services.shopee_csv import MAX_BYTES, import_csv

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "O CSV deve ter até 5 MB.")
    try:
        return await import_csv(session, user.id, bytes(content), generated_at)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


async def set_rule_destinations(
    session: AsyncSession, user: User, item: MiningRule, destination_ids: list[UUID]
) -> None:
    unique_ids = list(dict.fromkeys(destination_ids))
    destinations = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
        TelegramDestination.id.in_(unique_ids),
    ))).all() if unique_ids else []
    if len(destinations) != len(unique_ids):
        raise HTTPException(422, "Um ou mais destinos são inválidos ou não permitem publicação.")
    item.destination_ids = [str(destination_id) for destination_id in unique_ids]
    item.destination_id = destinations[0].id if destinations else None
    item.bot_id = destinations[0].bot_id if destinations else None


@router.get("/marketplace-categories", response_model=list[MarketplaceCategoryOut])
async def list_marketplace_categories(
    marketplace: str = "shopee",
    _: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    return (await session.scalars(
        select(MarketplaceCategory).where(
            MarketplaceCategory.marketplace == marketplace,
            MarketplaceCategory.active.is_(True),
        ).order_by(MarketplaceCategory.sort_order, MarketplaceCategory.name)
    )).all()


@router.get("/marketplaces/shopee/status")
async def shopee_status(user: User = Depends(current_user)):
    settings = app_settings()
    return {"configured": bool(settings.shopee_app_id and settings.shopee_secret)}


async def settings_for(user: User, session: AsyncSession) -> AutomationSettings:
    item = (
        await session.execute(
            select(AutomationSettings).where(AutomationSettings.user_id == user.id)
        )
    ).scalar_one_or_none()
    if not item:
        item = AutomationSettings(user_id=user.id)
        session.add(item)
        await session.commit()
        await session.refresh(item)
    return item


async def default_rule_for(user: User, session: AsyncSession) -> MiningRule:
    item = (await session.scalars(
        select(MiningRule)
        .where(
            MiningRule.user_id == user.id,
            MiningRule.marketplace == "shopee",
            MiningRule.name == "Automação inteligente",
        )
        .order_by(MiningRule.created_at)
    )).first()
    if item:
        return item
    destination = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
    ).order_by(TelegramDestination.created_at))).first()
    item = MiningRule(
        user_id=user.id,
        name="Automação inteligente",
        marketplace="shopee",
        enabled=True,
        categories=[],
        required_keywords=[],
        blocked_keywords=[],
        minimum_discount=10,
        minimum_rating=4.5,
        minimum_sales=100,
        run_every_minutes=30,
        bot_id=destination.bot_id if destination else None,
        destination_id=destination.id if destination else None,
        destination_ids=[str(destination.id)] if destination else [],
        filters={
            "delivery_mode": "review",
            "mining_enabled": False,
            "category_mode": "random",
            "minimum_discount": 10,
            "minimum_sales": 100,
            "minimum_rating": 4.5,
            "minimum_commission_value": 10,
            "prefer_key_sellers": True,
            "sort_by": "relevance",
        },
    )
    session.add(item)
    await session.flush()
    await session.execute(
        update(MiningRule)
        .where(MiningRule.user_id == user.id, MiningRule.id != item.id)
        .values(enabled=False)
    )
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/automation/settings", response_model=AutomationSettingsOut)
async def get_settings(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return await settings_for(user, session)


@router.put("/automation/settings", response_model=AutomationSettingsOut)
async def update_settings(
    data: AutomationSettingsIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    if data.maximum_interval_minutes < data.minimum_interval_minutes:
        raise HTTPException(422, "O intervalo máximo deve ser maior ou igual ao mínimo")
    if data.scheduled_send_enabled and data.operation_mode.value != "automatic":
        raise HTTPException(422, "O envio em massa exige Autoprovação + envio.")
    item = await settings_for(user, session)
    values = data.model_dump(exclude={"destination_ids", "destination_id", "bot_id"})
    for key, value in values.items():
        setattr(item, key, value)
    selected_ids = data.destination_ids or ([data.destination_id] if data.destination_id else [])
    await set_rule_destinations(session, user, item, selected_ids)
    if data.enabled and data.operation_mode.value == "automatic":
        destination = (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.user_id == user.id,
            TelegramDestination.active.is_(True),
            TelegramDestination.bot_can_post.is_(True),
        ).order_by(TelegramDestination.created_at))).first()
        if not destination:
            raise HTTPException(
                422,
                "Para ativar a autoprovação, conecte primeiro um canal com permissão de publicação.",
            )
        rules = (await session.scalars(select(MiningRule).where(
            MiningRule.user_id == user.id,
            MiningRule.enabled.is_(True),
        MiningRule.marketplace == "shopee",
        ))).all()
        for rule in rules:
            if not rule.destination_id:
                rule.destination_id = destination.id
                rule.bot_id = destination.bot_id
    session.add(
        SystemEvent(
            user_id=user.id,
            code="AUTOMATION_UPDATED",
            message="Configurações de automação atualizadas",
            details={"enabled": data.enabled, "mode": data.operation_mode.value},
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


@router.put("/automation/settings/continuous", response_model=AutomationSettingsOut)
async def update_continuous_settings(
    data: ContinuousAutomationIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    if data.maximum_interval_minutes < data.minimum_interval_minutes:
        raise HTTPException(422, "O intervalo máximo deve ser maior ou igual ao mínimo")
    item = await settings_for(user, session)
    if data.enabled and data.operation_mode.value == "automatic":
        destination = (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.user_id == user.id,
            TelegramDestination.active.is_(True),
            TelegramDestination.bot_can_post.is_(True),
        ).order_by(TelegramDestination.created_at))).first()
        if not destination:
            raise HTTPException(422, "Conecte um canal com permissão antes da publicação automática.")
        rules = (await session.scalars(select(MiningRule).where(
            MiningRule.user_id == user.id, MiningRule.enabled.is_(True),
        MiningRule.marketplace == "shopee",
        ))).all()
        for rule in rules:
            if not rule.destination_id:
                rule.destination_id, rule.bot_id = destination.id, destination.bot_id
    for key, value in data.model_dump().items():
        setattr(item, key, value)
    session.add(SystemEvent(user_id=user.id, code="CONTINUOUS_AUTOMATION_UPDATED",
        message="Automação contínua atualizada", details={"enabled": data.enabled}))
    await session.commit()
    await session.refresh(item)
    return item


@router.put("/automation/settings/schedule", response_model=AutomationSettingsOut)
async def update_scheduled_settings(
    data: ScheduledAutomationIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await settings_for(user, session)
    slots = data.model_dump(mode="json")["scheduled_slots"]
    item.scheduled_slots = slots
    item.scheduled_send_enabled = any(slot["active"] for slot in slots)
    if slots:
        item.scheduled_send_hour = slots[0]["hour"]
        item.scheduled_send_minute = slots[0]["minute"]
        item.scheduled_send_quantity = slots[0]["quantity"]
    session.add(SystemEvent(user_id=user.id, code="SCHEDULED_AUTOMATION_UPDATED",
        message="Agendamento de ofertas atualizado",
        details={"schedules": len(slots)}))
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/mining-rules", response_model=list[MiningRuleOut])
async def list_rules(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return [await default_rule_for(user, session)]


@router.put("/mining-rules/{rule_id}", response_model=MiningRuleOut)
async def update_rule(
    rule_id: UUID,
    data: MiningRuleIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await session.get(MiningRule, rule_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Regra não encontrada")
    if data.maximum_price is not None and data.minimum_price is not None:
        if data.maximum_price < data.minimum_price:
            raise HTTPException(422, "O preço máximo deve ser maior ou igual ao mínimo.")
    for key, value in data.model_dump().items():
        setattr(item, key, value)
    await session.execute(
        update(MiningRule)
        .where(MiningRule.user_id == user.id, MiningRule.id != item.id)
        .values(enabled=False)
    )
    session.add(SystemEvent(
        user_id=user.id,
        code="AUTOMATION_FILTERS_UPDATED",
        message="Filtros da automação inteligente atualizados",
        details={"rule_id": str(item.id)},
    ))
    await session.commit()
    await session.refresh(item)
    return item


@router.post("/mining-rules", response_model=MiningRuleOut, status_code=201)
async def create_rule(
    data: MiningRuleIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    values = data.model_dump(exclude={"destination_ids", "destination_id", "bot_id"})
    item = MiningRule(user_id=user.id, **values)
    await set_rule_destinations(session, user, item, data.destination_ids)
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


@router.post("/mining-rules/run-enabled")
async def run_enabled_rules(
    data: MiningRunIn | None = None,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    limit = data.limit if data else 50
    force_review = (data.force_review or data.delivery_mode is not None) if data else False
    if data and data.delivery_mode == "direct":
        targets = (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.user_id == user.id,
            TelegramDestination.id.in_(data.destination_ids),
            TelegramDestination.active.is_(True),
            TelegramDestination.bot_can_post.is_(True),
        ))).all()
        if not data.destination_ids or len(targets) != len(set(data.destination_ids)):
            raise HTTPException(422, "Selecione grupos válidos para publicar diretamente.")
    filtered = bool(data and data.search_mode == "filtered")
    if data and data.minimum_price is not None and data.maximum_price is not None:
        if data.maximum_price < data.minimum_price:
            raise HTTPException(422, "O preço máximo deve ser maior ou igual ao mínimo.")
    created_default = False
    automation = await settings_for(user, session)
    destination = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
    ).order_by(TelegramDestination.created_at))).first()
    if not force_review and automation.enabled and automation.operation_mode.value == "automatic" and not destination:
        raise HTTPException(
            422,
            "Autoprovação ativa, mas não existe canal com permissão para receber as ofertas.",
        )
    rules = (await session.scalars(select(MiningRule).where(
        MiningRule.user_id == user.id,
        MiningRule.enabled.is_(True),
        MiningRule.marketplace == "shopee",
    ).order_by(MiningRule.created_at))).all()
    if filtered and data and data.marketplace:
        rules = [rule for rule in rules if rule.marketplace == data.marketplace]
    if not rules:
        marketplace = data.marketplace if filtered and data and data.marketplace else "shopee"
        default_rule = MiningRule(
            user_id=user.id,
            name=f"Busca {marketplace.replace('_', ' ').title()}",
            marketplace=marketplace,
            enabled=True,
            categories=[],
            required_keywords=[],
            blocked_keywords=[],
            minimum_discount=0,
            minimum_sales=0,
            run_every_minutes=60,
            filters={"mining_enabled": False, "delivery_mode": "review"},
            bot_id=destination.bot_id if destination else None,
            destination_id=destination.id if destination else None,
            destination_ids=[str(destination.id)] if destination else [],
        )
        session.add(default_rule)
        await session.commit()
        await session.refresh(default_rule)
        rules = [default_rule]
        created_default = True
    elif automation.enabled and automation.operation_mode.value == "automatic" and destination:
        for rule in rules:
            if not rule.destination_id:
                rule.bot_id = destination.bot_id
                rule.destination_id = destination.id
        await session.commit()
    found = accepted = 0
    failures = []
    warnings = []
    scan_filters = None
    if filtered and data:
        category = None
        if data.category and data.marketplace == "shopee":
            category = (await session.execute(select(MarketplaceCategory).where(
                MarketplaceCategory.marketplace == "shopee",
                MarketplaceCategory.name == data.category,
                MarketplaceCategory.active.is_(True),
            ))).scalar_one_or_none()
        keywords = [data.product_type] if data.product_type else []
        search_keywords = list(keywords)
        selected_category_id = category_id(category) if category else None
        if data.category and not data.product_type and not selected_category_id:
            search_keywords.append("plus size" if category and category.slug == "roupas-plus-size" else data.category)
        scan_filters = {
            "search_mode": data.search_mode,
            "required_keywords": keywords,
            "search_keywords": search_keywords,
            "categories": [],
            "category_name": data.category,
            "product_cat_id": selected_category_id,
            "store": data.store,
            "shop_id": data.store if data.store and data.store.isdigit() else None,
            "minimum_price": data.minimum_price,
            "maximum_price": data.maximum_price,
            "minimum_discount": data.minimum_discount or 0,
            "minimum_sales": data.minimum_sales or 0,
            "minimum_rating": data.minimum_rating,
            "minimum_commission_rate": data.minimum_commission_rate,
            "minimum_commission_value": data.minimum_commission_value,
            "discount_mode": data.discount_mode,
            "search_term": data.product_type,
            "only_main_product": data.only_main_product or bool(data.product_type),
            "prefer_key_sellers": data.prefer_key_sellers,
            "sort_by": data.sort_by,
        }
    candidate_ids = []
    for rule in rules:
        run = await scan_rule(
            session, rule, limit=limit, force_review=force_review, filters=scan_filters
        )
        found += run.items_found
        accepted += run.items_accepted
        candidate_ids.extend(str(identity) for identity in getattr(run, "candidate_ids", []))
        warnings.extend(getattr(run, "warnings", []))
        if run.status.value == "failed":
            failures.append({"rule_id": str(rule.id), "name": rule.name, "error": run.error_message})
    if len(failures) == len(rules):
        raise HTTPException(502, failures[0]["error"] or "Falha ao executar as fontes.")
    sent = 0
    if data and data.delivery_mode == "direct":
        selected = (await session.scalars(select(ProductCandidate).where(
            ProductCandidate.user_id == user.id,
            ProductCandidate.id.in_([UUID(str(identity)) for identity in candidate_ids]),
            ProductCandidate.status == CandidateStatus.pending_review,
        ).with_for_update())).all()
        for candidate in selected:
            if candidate.affiliate_url:
                await promote_candidate(session, candidate, require_automatic=False,
                                        destination_ids=data.destination_ids)
        await session.commit()
        for candidate in selected:
            sent += await send_whatsapp_candidate(session, candidate.id, user.id)
            sent += await process_publication_queue(session, user_id=user.id,
                                                     candidate_id=candidate.id, force=True)
    elif not force_review:
        sent = await process_publication_queue(session, user_id=user.id)
    mined_candidates = (await session.scalars(select(ProductCandidate).where(
        ProductCandidate.user_id == user.id,
        ProductCandidate.id.in_([UUID(str(identity)) for identity in dict.fromkeys(candidate_ids)]),
    ))).all() if candidate_ids else []
    by_id = {str(item.id): item for item in mined_candidates}
    return {
        "products": [{"id": identity, "title": by_id[identity].title,
                      "product_url": by_id[identity].product_url}
                     for identity in dict.fromkeys(candidate_ids) if identity in by_id],
        "rules_run": len(rules), "found": found, "accepted": accepted,
        "failures": failures, "created_default": created_default,
        "warnings": warnings,
        "sent": sent, "requested_limit": limit, "force_review": force_review,
        "search_mode": data.search_mode if data else "automatic",
        "candidate_ids": candidate_ids,
    }


@router.post("/mining-rules/{rule_id}/run")
async def run_rule(
    rule_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    item = await session.get(MiningRule, rule_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Regra não encontrada")
    run = await scan_rule(session, item)
    if run.status.value == "failed":
        raise HTTPException(502, run.error_message or "Falha no scanner")
    sent = await process_publication_queue(session, user_id=user.id)
    return {
        "id": str(run.id), "found": run.items_found,
        "accepted": run.items_accepted, "sent": sent,
    }


@router.delete("/mining-rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    item = await session.get(MiningRule, rule_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Regra não encontrada")
    await session.delete(item)
    await session.commit()


@router.get("/candidates", response_model=list[CandidateOut])
async def candidates(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return (
        await session.scalars(
            select(ProductCandidate)
            .where(
                ProductCandidate.user_id == user.id,
                ProductCandidate.status == CandidateStatus.pending_review,
            )
            .order_by(ProductCandidate.created_at.desc())
        )
    ).all()


@router.delete("/candidates/pending")
async def clear_pending_candidates(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    result = await session.execute(
        update(ProductCandidate).where(
            ProductCandidate.user_id == user.id,
            ProductCandidate.status == CandidateStatus.pending_review,
        ).values(
            status=CandidateStatus.rejected,
            rejection_reason="Fila limpa pelo usuário",
            reviewed_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return {"removed": result.rowcount or 0}


@router.post("/candidates", response_model=CandidateOut, status_code=201)
async def create_candidate(
    data: CandidateCreate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    discount = data.discount_percentage or (
        int(((data.original_price - data.current_price) / data.original_price) * 100)
        if data.original_price and data.original_price > data.current_price
        else 0
    )
    score = min(
        100,
        discount * 2
        + (10 if data.rating and data.rating >= 4.5 else 0)
        + (10 if data.sales_count and data.sales_count >= 100 else 0),
    )
    item = ProductCandidate(
        user_id=user.id,
        **data.model_dump(exclude={"discount_percentage"}),
        discount_percentage=discount,
        offer_score=score,
        status=CandidateStatus.pending_review,
    )
    item.message_text = message_for(NormalizedProduct(
        marketplace=data.marketplace, external_id=data.external_id, title=data.title,
        image_url=data.image_url, product_url=data.product_url, price=data.current_price,
        original_price=data.original_price, discount_percentage=discount,
        sales_count=data.sales_count, rating=data.rating, stock_quantity=data.stock_quantity,
        category_id=data.marketplace_category_id, category_name=data.category_name,
    ), data.affiliate_url)
    if data.marketplace == "mercado_livre":
        commission = await estimate_commission(
            session, data.current_price, data.title, data.category_name
        )
        item.category_name = commission.category
        item.direct_commission_rate = commission.direct_rate
        item.indirect_commission_rate = commission.indirect_rate
        item.coupon_commission_rate = commission.coupon_rate
        item.estimated_direct_commission = commission.direct_value
        item.estimated_indirect_commission = commission.indirect_value
        item.estimated_coupon_commission = commission.coupon_value
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


@router.post("/candidates/approve-bulk")
async def approve_candidates_bulk(
    data: CandidateBulkApprove,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    if data.plan:
        try:
            resolve_plan(data.plan)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if data.send_now and data.plan.mode != "queue":
            raise HTTPException(422, "Escolha agendar ou postar agora.")
    destination_ids = list(dict.fromkeys(data.destination_ids))
    destinations = await selected_destinations(session, user.id, destination_ids)
    if len(destinations) != len(destination_ids):
        raise HTTPException(
            422,
            "Selecione um ou mais grupos válidos com permissão de publicação.",
        )
    unique_ids = list(dict.fromkeys(data.candidate_ids))
    candidates = (await session.scalars(select(ProductCandidate).where(
        ProductCandidate.user_id == user.id,
        ProductCandidate.id.in_(unique_ids),
        ProductCandidate.status == CandidateStatus.pending_review,
    ).order_by(ProductCandidate.id).with_for_update())).all()
    by_id = {candidate.id: candidate for candidate in candidates}
    missing = [str(candidate_id) for candidate_id in unique_ids if candidate_id not in by_id]
    if missing:
        raise HTTPException(409, "Uma ou mais ofertas selecionadas já foram revisadas.")
    if not data.send_now and any(not candidate.affiliate_url for candidate in candidates):
        raise HTTPException(422, "Complete os links afiliados antes de adicionar as ofertas à fila.")
    for candidate_id in unique_ids:
        await promote_candidate(
            session, by_id[candidate_id], require_automatic=False,
            destination_ids=destination_ids,
        )
        await plan_candidate_queue(session, candidate_id, data.plan)
    await session.commit()
    sent = 0
    if data.send_now:
        for candidate_id in unique_ids:
            sent += await send_whatsapp_candidate(session, candidate_id, user.id)
            sent += await process_publication_queue(
                session, user_id=user.id, candidate_id=candidate_id, force=True, limit=50
            )
    return {"approved": len(unique_ids), "sent": sent}


@router.post("/candidates/{candidate_id}/approve", response_model=OfferOut)
async def approve_candidate(
    candidate_id: UUID,
    data: CandidateApprove,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    if data.plan:
        try:
            resolve_plan(data.plan)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if data.send_now and data.plan.mode != "queue":
            raise HTTPException(422, "Escolha agendar ou postar agora.")
    item = await session.scalar(select(ProductCandidate).where(
        ProductCandidate.id == candidate_id, ProductCandidate.user_id == user.id,
    ).with_for_update())
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Candidato não encontrado")
    if item.status != CandidateStatus.pending_review:
        raise HTTPException(409, "Este candidato já foi revisado")
    if not data.send_now and not (data.affiliate_url or item.affiliate_url):
        raise HTTPException(422, "Complete o link afiliado antes de adicionar à fila.")
    destination_ids = list(dict.fromkeys(data.destination_ids))
    destinations = await selected_destinations(session, user.id, destination_ids)
    if len(destinations) != len(destination_ids):
        raise HTTPException(
            422,
            "Selecione um ou mais grupos válidos com permissão de publicação.",
        )
    offer = await promote_candidate(
        session, item, message_text=data.message_text,
        affiliate_url=data.affiliate_url, require_automatic=False,
        destination_ids=destination_ids,
    )
    await plan_candidate_queue(session, item.id, data.plan)
    await session.commit()
    if data.send_now:
        await process_publication_queue(session, user_id=user.id, candidate_id=item.id, force=True)
    if data.send_now:
        await send_whatsapp_candidate(session, item.id, user.id)
    await session.refresh(offer, ["product"])
    return offer


@router.post("/candidates/{candidate_id}/reject", response_model=CandidateOut)
async def reject_candidate(
    candidate_id: UUID,
    data: CandidateReject,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await session.get(ProductCandidate, candidate_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Candidato não encontrado")
    item.status = CandidateStatus.rejected
    item.rejection_reason = data.reason
    item.reviewed_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(item)
    return item


@router.get("/system-events")
async def events(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    items = (
        await session.scalars(
            select(SystemEvent)
            .where(SystemEvent.user_id == user.id)
            .order_by(SystemEvent.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "id": str(x.id),
            "severity": x.severity,
            "code": x.code,
            "message": x.message,
            "details": x.details,
            "created_at": x.created_at,
        }
        for x in items
    ]


@router.get("/automation/status")
async def automation_status(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    now = datetime.now(UTC)
    settings = await settings_for(user, session)
    rule = await default_rule_for(user, session)
    last_scan = (await session.scalars(
        select(ScanRun).where(ScanRun.user_id == user.id)
        .order_by(ScanRun.started_at.desc()).limit(1)
    )).first()
    last_publication = (await session.scalars(
        select(Publication)
        .join(TelegramDestination, TelegramDestination.id == Publication.destination_id)
        .where(
            TelegramDestination.user_id == user.id,
            Publication.status == PublicationStatus.sent,
        )
        .order_by(Publication.sent_at.desc()).limit(1)
    )).first()
    last_scan_event = (await session.scalars(
        select(SystemEvent).where(
            SystemEvent.user_id == user.id,
            SystemEvent.code == "SCAN_COMPLETED",
        ).order_by(SystemEvent.created_at.desc()).limit(1)
    )).first()
    errors = (await session.scalars(
        select(SystemEvent).where(
            SystemEvent.user_id == user.id,
            SystemEvent.severity == "error",
        ).order_by(SystemEvent.created_at.desc()).limit(10)
    )).all()
    heartbeat_limit = now - timedelta(minutes=3)
    last_sent_at = last_publication.sent_at if last_publication else None
    return {
        "enabled": settings.enabled,
        "last_scan_at": last_scan.finished_at if last_scan else rule.last_run_at,
        "next_scan_at": rule.next_run_at,
        "last_send_at": last_sent_at,
        "next_send_earliest_at": (
            last_sent_at + timedelta(minutes=settings.minimum_interval_minutes)
            if last_sent_at else None
        ),
        "next_send_latest_at": (
            last_sent_at + timedelta(minutes=settings.maximum_interval_minutes)
            if last_sent_at else None
        ),
        "worker_online": bool(
            settings.last_worker_heartbeat_at
            and settings.last_worker_heartbeat_at >= heartbeat_limit
        ),
        "scheduler_online": bool(
            settings.last_scheduler_heartbeat_at
            and settings.last_scheduler_heartbeat_at >= heartbeat_limit
        ),
        "last_worker_heartbeat_at": settings.last_worker_heartbeat_at,
        "last_scheduler_heartbeat_at": settings.last_scheduler_heartbeat_at,
        "rejection_reasons": (last_scan_event.details or {}).get("rejections", {})
        if last_scan_event else {},
        "errors": [{
            "id": str(event.id), "message": event.message,
            "details": event.details, "created_at": event.created_at,
        } for event in errors],
    }


async def send_whatsapp_candidate(session, candidate_id, user_id):
    from app.db.base import WhatsAppPublication
    from app.services.whatsapp import send_now
    ids = (await session.scalars(select(WhatsAppPublication.id).where(
        WhatsAppPublication.candidate_id == candidate_id, WhatsAppPublication.user_id == user_id,
        WhatsAppPublication.status == "pending"))).all()
    for identity in ids:
        await send_now(session, identity, user_id)
    return len(ids)
