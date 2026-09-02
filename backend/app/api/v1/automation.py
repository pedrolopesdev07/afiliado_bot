from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.config import get_settings as app_settings
from app.db.base import (
    AutomationSettings,
    CandidateStatus,
    MercadoLivreCredential,
    MiningRule,
    ProductCandidate,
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
    MiningRuleIn,
    MiningRuleOut,
    MiningRunIn,
    OfferOut,
)
from app.services.automation import (
    message_for,
    process_publication_queue,
    promote_candidate,
    scan_rule,
)
from app.services.commissions import estimate_commission
from app.services.marketplaces import NormalizedProduct
from app.services.mercado_livre_auth import (
    MercadoLivreAuthError,
    authorization_url,
    exchange_code,
    save_credential,
    validate_state,
)

router = APIRouter()


@router.get("/marketplaces/mercado-livre/status")
async def mercado_livre_status(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    credential = (await session.execute(select(MercadoLivreCredential).where(
        MercadoLivreCredential.user_id == user.id))).scalar_one_or_none()
    return {"connected": credential is not None,
            "external_user_id": credential.external_user_id if credential else None}


@router.get("/marketplaces/shopee/status")
async def shopee_status(user: User = Depends(current_user)):
    settings = app_settings()
    return {"configured": bool(settings.shopee_app_id and settings.shopee_secret)}


@router.get("/marketplaces/mercado-livre/connect")
async def mercado_livre_connect(user: User = Depends(current_user)):
    try:
        return {"url": authorization_url(str(user.id))}
    except MercadoLivreAuthError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/marketplaces/mercado-livre/callback")
async def mercado_livre_callback(
    code: str, state: str, session: AsyncSession = Depends(get_session)
):
    try:
        user_id = UUID(validate_state(state))
        user = await session.get(User, user_id)
        if not user or not user.is_active:
            raise MercadoLivreAuthError("Usuário inválido.")
        payload = await exchange_code(code)
        await save_credential(session, user.id, payload)
        return RedirectResponse(f"{app_settings().frontend_url}/automation?mercado_livre=connected")
    except MercadoLivreAuthError as exc:
        raise HTTPException(400, str(exc)) from exc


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
    if data.bulk_enabled and data.operation_mode.value != "automatic":
        raise HTTPException(422, "O envio em massa exige Autoprovação + envio.")
    item = await settings_for(user, session)
    for key, value in data.model_dump().items():
        setattr(item, key, value)
    if (data.enabled or data.bulk_enabled) and data.operation_mode.value == "automatic":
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


@router.get("/mining-rules", response_model=list[MiningRuleOut])
async def list_rules(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return (
        await session.scalars(
            select(MiningRule)
            .where(MiningRule.user_id == user.id)
            .order_by(MiningRule.created_at.desc())
        )
    ).all()


@router.post("/mining-rules", response_model=MiningRuleOut, status_code=201)
async def create_rule(
    data: MiningRuleIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    item = MiningRule(user_id=user.id, **data.model_dump())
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
    limit = data.limit if data else 20
    force_review = data.force_review if data else False
    created_default = False
    automation = await settings_for(user, session)
    destination = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
    ).order_by(TelegramDestination.created_at))).first()
    if automation.enabled and automation.operation_mode.value == "automatic" and not destination:
        raise HTTPException(
            422,
            "Autoprovação ativa, mas não existe canal com permissão para receber as ofertas.",
        )
    rules = (await session.scalars(select(MiningRule).where(
        MiningRule.user_id == user.id,
        MiningRule.enabled.is_(True),
    ).order_by(MiningRule.created_at))).all()
    if not rules:
        default_rule = MiningRule(
            user_id=user.id,
            name="Melhores ofertas Shopee",
            marketplace="shopee",
            enabled=True,
            categories=[],
            required_keywords=[],
            blocked_keywords=[],
            minimum_discount=0,
            minimum_sales=0,
            run_every_minutes=60,
            bot_id=destination.bot_id if destination else None,
            destination_id=destination.id if destination else None,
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
    for rule in rules:
        run = await scan_rule(session, rule, limit=limit, force_review=force_review)
        found += run.items_found
        accepted += run.items_accepted
        if run.status.value == "failed":
            failures.append({"rule_id": str(rule.id), "name": rule.name, "error": run.error_message})
    if len(failures) == len(rules):
        raise HTTPException(502, failures[0]["error"] or "Falha ao executar as fontes.")
    sent = await process_publication_queue(session)
    return {
        "rules_run": len(rules), "found": found, "accepted": accepted,
        "failures": failures, "created_default": created_default,
        "sent": sent, "requested_limit": limit, "force_review": force_review,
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
    sent = await process_publication_queue(session)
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
    destination = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
    ).order_by(TelegramDestination.created_at))).first()
    if not destination:
        raise HTTPException(
            422,
            "Conecte um canal ou grupo com permissão de publicação antes de enviar.",
        )
    unique_ids = list(dict.fromkeys(data.candidate_ids))
    candidates = (await session.scalars(select(ProductCandidate).where(
        ProductCandidate.user_id == user.id,
        ProductCandidate.id.in_(unique_ids),
        ProductCandidate.status == CandidateStatus.pending_review,
    ))).all()
    by_id = {candidate.id: candidate for candidate in candidates}
    missing = [str(candidate_id) for candidate_id in unique_ids if candidate_id not in by_id]
    if missing:
        raise HTTPException(409, "Uma ou mais ofertas selecionadas já foram revisadas.")
    for candidate_id in unique_ids:
        await promote_candidate(session, by_id[candidate_id], require_automatic=False)
    await session.commit()
    sent = 0
    for candidate_id in unique_ids:
        sent += await process_publication_queue(
            session, candidate_id=candidate_id, force=True, limit=1
        )
    return {"approved": len(unique_ids), "sent": sent}


@router.post("/candidates/{candidate_id}/approve", response_model=OfferOut)
async def approve_candidate(
    candidate_id: UUID,
    data: CandidateApprove,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await session.get(ProductCandidate, candidate_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Candidato não encontrado")
    if item.status != CandidateStatus.pending_review:
        raise HTTPException(409, "Este candidato já foi revisado")
    destination = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id,
        TelegramDestination.active.is_(True),
        TelegramDestination.bot_can_post.is_(True),
    ).order_by(TelegramDestination.created_at))).first()
    if not destination:
        raise HTTPException(
            422,
            "Conecte um canal ou grupo com permissão de publicação antes de aprovar.",
        )
    offer = await promote_candidate(
        session, item, message_text=data.message_text,
        affiliate_url=data.affiliate_url, require_automatic=False,
    )
    await session.commit()
    await process_publication_queue(session, candidate_id=item.id, force=True)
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
