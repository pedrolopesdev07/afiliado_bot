"""Shared review and publication controls for marketplace offers."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.api.v1.automation import settings_for
from app.api.v1.link_imports import SettingsIn
from app.db.base import (
    CandidateStatus,
    LinkImportBatch,
    MiningRule,
    Offer,
    Product,
    ProductCandidate,
    Publication,
    PublicationQueue,
    PublicationStatus,
    QueueStatus,
    TelegramBot,
    TelegramDestination,
    User,
    WhatsAppAccount,
    WhatsAppDestination,
    WhatsAppPublication,
)
from app.db.session import get_session
from app.schemas import CandidateOut
from app.services.affiliate_lifetime import (
    AffiliateGeneratedAt,
    lifetime,
    queued_offers,
    require_valid_link,
)
from app.services.automation import process_publication_queue
from app.services.publication_planning import (
    PublicationPlan,
    PublicationPolicy,
    QueueOrder,
    resolve_plan,
    validate_rhythm_profiles,
)
from app.services.queue_diagnostics import diagnose

router = APIRouter(prefix="/automation", tags=["Central de ofertas"])


@router.post("/publication-queue/clear-expired")
async def clear_expired_queue(user: User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)):
    now = datetime.now(UTC)
    offer_ids = [offer.id for offer, product in await queued_offers(session, user.id)
                 if lifetime(offer, product.marketplace, now)["affiliate_expired"]]
    cleared = 0
    if offer_ids:
        for model in (PublicationQueue, WhatsAppPublication):
            result = await session.execute(update(model).where(
                model.user_id == user.id, model.offer_id.in_(offer_ids),
                model.status.in_(["pending", "failed"]),
            ).values(status="cancelled").returning(model.id))
            cleared += len(result.all())
        await session.commit()
    return {"cleared": cleared}


@router.post("/publication-queue/clear-failed")
async def clear_failed_queue(user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    cleared = 0
    for model in (PublicationQueue, WhatsAppPublication):
        result = await session.execute(update(model).where(
            model.user_id == user.id, model.status == "failed",
        ).values(status="cancelled").returning(model.id))
        cleared += len(result.all())
    await session.commit()
    return {"cleared": cleared}


@router.post("/publication-queue/clear-uncertain")
async def clear_uncertain_queue(user: User = Depends(current_user),
                                session: AsyncSession = Depends(get_session)):
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    cleared = 0
    for model, started, error in (
        (PublicationQueue, PublicationQueue.locked_at, "last_error"),
        (WhatsAppPublication, WhatsAppPublication.started_at, "error"),
    ):
        result = await session.execute(update(model).where(
            model.user_id == user.id, model.status == "processing", started <= cutoff,
        ).values(**{
            "status": "cancelled",
            error: "Removida da fila pelo usuário. Resultado do envio permanece incerto; sem reenvio automático.",
        }).returning(model.id).execution_options(synchronize_session="fetch"))
        cleared += len(result.all())
    await session.commit()
    return {"cleared": cleared}


class QueueSelection(BaseModel):
    channel: Literal["telegram", "whatsapp"]
    id: UUID


class ClearPendingQueue(BaseModel):
    all_pending: bool = False
    items: list[QueueSelection] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_scope(self):
        if self.all_pending == bool(self.items):
            raise ValueError("Escolha toda a fila ou uma lista de publicações.")
        return self


@router.post("/publication-queue/clear-pending")
async def clear_pending_queue(data: ClearPendingQueue, user: User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)):
    cleared = 0
    for channel, model in (("telegram", PublicationQueue), ("whatsapp", WhatsAppPublication)):
        statement = update(model).where(model.user_id == user.id, model.status == "pending")
        if not data.all_pending:
            ids = [item.id for item in data.items if item.channel == channel]
            if not ids:
                continue
            statement = statement.where(model.id.in_(ids))
        result = await session.execute(statement.values(status="cancelled").returning(model.id))
        cleared += len(result.all())
    await session.commit()
    return {"cleared": cleared}


class ReviewEdit(BaseModel):
    affiliate_generated_at: AffiliateGeneratedAt | None = None
    image_url: HttpUrl | Literal[""] | None = Field(default=None, max_length=2048)
    title: str = Field(min_length=2, max_length=500)
    current_price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    affiliate_url: str | None = Field(default=None, max_length=2048)
    message_text: str = Field(min_length=1, max_length=1024)


class QueueEdit(BaseModel):
    message_text: str = Field(min_length=1, max_length=1024)
    priority: int = Field(default=0, ge=0, le=100)
    plan: PublicationPlan | None = None
    destination_id: UUID | None = None


class QueueAction(BaseModel):
    action: Literal["cancel", "retry", "send", "confirm_sent", "confirm_not_sent"]


class PublicationSettingsIn(SettingsIn):
    policy: PublicationPolicy = Field(default_factory=PublicationPolicy)
    repeat_block_days: int = Field(default=30, ge=0, le=365)

    @model_validator(mode="after")
    def unique_rhythm_profiles(self):
        validate_rhythm_profiles(self.policy.rhythm_profiles)
        return self


def settings_out(settings):
    return {**{key: getattr(settings, key) for key in SettingsIn.model_fields},
            "policy": PublicationPolicy.model_validate(settings.publication_policy or {}).model_dump(mode="json"),
            "repeat_block_days": settings.repeat_block_days}


@router.get("/publication-settings")
async def get_publication_settings(user: User = Depends(current_user),
                                   session: AsyncSession = Depends(get_session)):
    return settings_out(await settings_for(user, session))


@router.patch("/publication-settings")
async def publication_settings(data: PublicationSettingsIn, user: User = Depends(current_user),
                               session: AsyncSession = Depends(get_session)):
    data = PublicationSettingsIn.model_validate(data.model_dump())
    if data.policy.bot_id:
        from app.services.automation_destinations import selected_destinations
        bot = await session.scalar(select(TelegramBot).where(
            TelegramBot.id == data.policy.bot_id, TelegramBot.user_id == user.id,
            TelegramBot.active.is_(True)))
        account = await session.scalar(select(WhatsAppAccount).where(
            WhatsAppAccount.id == data.policy.bot_id, WhatsAppAccount.user_id == user.id))
        if not bot and not account:
            raise HTTPException(422, "Escolha um bot ou número da sua conta.")
    if data.policy.destination_ids:
        from app.services.automation_destinations import selected_destinations
        destinations = await selected_destinations(session, user.id, data.policy.destination_ids)
        if len(destinations) != len(data.policy.destination_ids) or (data.policy.bot_id and any(
            (d.account_id if isinstance(d, WhatsAppDestination) else d.bot_id) != data.policy.bot_id
            for d in destinations
        )):
            raise HTTPException(422, "Escolha grupos selecionados pertencentes ao bot ou número.")
    settings = await settings_for(user, session)
    rules = (await session.scalars(select(MiningRule).where(MiningRule.user_id == user.id)
                                  .with_for_update())).all()
    for rule in rules:
        filters = dict(rule.filters or {})
        filters.setdefault("mining_enabled", bool(settings.enabled and rule.enabled))
        filters.setdefault("delivery_mode", "review")
        rule.filters = filters
    settings.publication_policy = data.policy.model_dump(mode="json")
    for key, value in data.model_dump(exclude={"policy"}).items():
        setattr(settings, key, value)
    batches = (await session.scalars(select(LinkImportBatch).where(
        LinkImportBatch.user_id == user.id,
    ).with_for_update())).all()
    for batch in batches:
        for key, value in data.model_dump(exclude={"policy"}).items():
            setattr(batch, key, value)
    # This control governs the continuous queue, not a previous scheduled job.
    settings.scheduled_send_enabled = False
    await session.commit()
    return settings_out(settings)


class QueueOrderIn(BaseModel):
    queue_order: QueueOrder
    reshuffle: bool = False


@router.patch("/publication-settings/order")
async def publication_queue_order(data: QueueOrderIn, user: User = Depends(current_user),
                                  session: AsyncSession = Depends(get_session)):
    settings = await settings_for(user, session)
    settings.publication_policy = {
        **(settings.publication_policy or {}),
        "queue_order": "random" if data.reshuffle else data.queue_order,
        **({"queue_random_seed": uuid4().hex} if data.reshuffle else {}),
    }
    await session.commit()
    return settings_out(settings)


class PublicationStateIn(BaseModel):
    enabled: bool


@router.patch("/publication-settings/state")
async def publication_state(data: PublicationStateIn, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    settings = await settings_for(user, session)
    rules = (await session.scalars(select(MiningRule).where(
        MiningRule.user_id == user.id).with_for_update())).all()
    for rule in rules:
        filters = dict(rule.filters or {})
        filters.setdefault("mining_enabled", bool(settings.enabled and rule.enabled))
        filters.setdefault("delivery_mode", "review")
        rule.filters = filters
    settings.enabled = data.enabled
    settings.scheduled_send_enabled = False
    batches = (await session.scalars(select(LinkImportBatch).where(
        LinkImportBatch.user_id == user.id).with_for_update())).all()
    for batch in batches:
        batch.enabled = data.enabled
    await session.commit()
    return settings_out(settings)


@router.patch("/review/{candidate_id}", response_model=CandidateOut)
async def edit_review(candidate_id: UUID, data: ReviewEdit,
                      user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    candidate = await session.scalar(select(ProductCandidate).where(
        ProductCandidate.id == candidate_id, ProductCandidate.user_id == user.id,
    ).with_for_update())
    if not candidate:
        raise HTTPException(404, "Oferta não encontrada.")
    if candidate.status != CandidateStatus.pending_review:
        raise HTTPException(409, "Esta oferta já saiu da revisão. Atualize a página.")
    if not data.title.strip() or not data.message_text.strip():
        raise HTTPException(422, "Preencha título e mensagem.")
    if data.affiliate_generated_at and data.affiliate_generated_at > datetime.now(UTC):
        raise HTTPException(422, "A geração do link não pode estar no futuro.")
    if data.affiliate_url != candidate.affiliate_url:
        candidate.affiliate_generated_at = data.affiliate_generated_at
        candidate.affiliate_registered_at = datetime.now(UTC)
    elif data.affiliate_generated_at is not None:
        candidate.affiliate_generated_at = data.affiliate_generated_at
    for key, value in data.model_dump(exclude={"image_url", "affiliate_generated_at"}).items():
        setattr(candidate, key, value)
    if data.image_url is not None:
        candidate.image_url = str(data.image_url)
    await session.commit()
    await session.refresh(candidate)
    return candidate


@router.post("/offers/{offer_id}/review", response_model=CandidateOut)
async def offer_to_review(offer_id: UUID, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    offer = await session.scalar(select(Offer).where(
        Offer.id == offer_id, Offer.user_id == user.id,
    ).with_for_update())
    if not offer:
        raise HTTPException(404, "Oferta não encontrada.")
    queued = await session.scalar(select(PublicationQueue.id).where(
        PublicationQueue.offer_id == offer.id,
        PublicationQueue.status.in_([QueueStatus.pending, QueueStatus.processing, QueueStatus.completed]),
    ))
    if queued:
        raise HTTPException(409, "Esta oferta já está na publicação. Gerencie-a na fila de postagem.")
    product = await session.get(Product, offer.product_id)
    candidate = await session.scalar(select(ProductCandidate).where(
        ProductCandidate.user_id == user.id,
        ProductCandidate.marketplace == product.marketplace,
        ProductCandidate.external_id == product.external_id,
    ).with_for_update())
    if candidate and candidate.status in (CandidateStatus.queued, CandidateStatus.published):
        raise HTTPException(409, "Este produto já foi aprovado para publicação.")
    if candidate and (candidate.discovery_metadata or {}).get("review_offer_id") == str(offer.id):
        return candidate
    if candidate is None:
        candidate = ProductCandidate(user_id=user.id, marketplace=product.marketplace,
                                     external_id=product.external_id)
        session.add(candidate)
    candidate.title, candidate.image_url = product.title, product.image_url
    candidate.product_url = product.product_url
    candidate.current_price, candidate.original_price = offer.price_snapshot, offer.original_price_snapshot
    candidate.discount_percentage = offer.discount_snapshot
    candidate.affiliate_url = offer.affiliate_url
    candidate.affiliate_generated_at = offer.affiliate_generated_at
    candidate.affiliate_registered_at = offer.affiliate_registered_at or offer.created_at
    candidate.message_text = offer.edited_text or offer.generated_text
    candidate.status = CandidateStatus.pending_review
    candidate.reviewed_at = None
    candidate.discovery_metadata = {**(candidate.discovery_metadata or {}), "review_offer_id": str(offer.id)}
    await session.commit()
    await session.refresh(candidate)
    return candidate


@router.get("/publication-queue")
async def publication_queue(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    settings = await settings_for(user, session)
    preferred = (settings.publication_policy or {}).get("preferred_marketplace", "none")
    rows = (await session.execute(select(PublicationQueue, Offer, Product, TelegramDestination, TelegramBot)
        .join(Offer, Offer.id == PublicationQueue.offer_id)
        .join(Product, Product.id == Offer.product_id)
        .join(TelegramDestination, TelegramDestination.id == PublicationQueue.destination_id)
        .join(TelegramBot, TelegramBot.id == PublicationQueue.bot_id)
        .where(PublicationQueue.user_id == user.id)
        .order_by(PublicationQueue.priority.desc(), case((Product.marketplace == preferred, 1), else_=0).desc(),
                  PublicationQueue.available_at, PublicationQueue.created_at))).all()
    policy = PublicationPolicy.model_validate(settings.publication_policy or {})
    batches = {b.id: b for b in (await session.scalars(select(LinkImportBatch).where(LinkImportBatch.user_id == user.id))).all()}
    history = (await session.execute(select(Publication.destination_id, Publication.bot_id, Publication.sent_at,
        Product.marketplace, Product.external_id).join(Offer, Offer.id == Publication.offer_id)
        .join(Product, Product.id == Offer.product_id).where(Offer.user_id == user.id,
        Publication.status == PublicationStatus.sent, Publication.sent_at >= datetime.now(UTC) - timedelta(days=366)))).all()
    result = [{**diagnose(q, batches.get(q.link_batch_id) if q.link_batch_id else settings, policy, bot, dest, history, product),
             **lifetime(offer, product.marketplace),
             "offer_id": offer.id, "affiliate_url": offer.affiliate_url,
             "id": q.id, "title": product.title, "marketplace": product.marketplace,
             "category": product.category, "current_price": offer.price_snapshot,
             "created_at": q.created_at,
             "destination": dest.name, "message_text": offer.edited_text or offer.generated_text,
             "status": q.status, "error": q.last_error, "priority": q.priority,
             "link_batch_id": q.link_batch_id, "available_at": q.available_at,
             "scheduled_for": q.scheduled_for, "expires_at": q.expires_at,
             "bot_id": bot.id, "bot_name": bot.name, "destination_id": dest.id}
            for q, offer, product, dest, bot in rows]
    from app.services.whatsapp import automation_delay
    wa_rows = (await session.execute(select(WhatsAppPublication, WhatsAppAccount, WhatsAppDestination, Product, Offer)
        .join(WhatsAppAccount, WhatsAppAccount.id == WhatsAppPublication.account_id)
        .join(WhatsAppDestination, WhatsAppDestination.id == WhatsAppPublication.destination_id)
        .join(Offer, Offer.id == WhatsAppPublication.offer_id)
        .join(Product, Product.id == Offer.product_id)
        .where(WhatsAppPublication.user_id == user.id))).all()
    for q, account, dest, product, offer in wa_rows:
        reason, eligible = await automation_delay(session, account, q) if q.status == "pending" else (None, None)
        result.append({**lifetime(offer, product.marketplace), "offer_id": offer.id, "affiliate_url": offer.affiliate_url, "id": q.id, "channel": "whatsapp", "title": product.title, "marketplace": product.marketplace,
            "category": product.category, "current_price": offer.price_snapshot,
            "created_at": q.created_at, "available_at": q.scheduled_for,
            "destination": dest.name, "message_text": q.text, "status": "completed" if q.status == "sent" else q.status,
            "error": q.error, "priority": q.priority, "link_batch_id": None,
            "scheduled_for": q.scheduled_for, "expires_at": q.expires_at,
            "bot_id": account.id, "bot_name": f"WhatsApp · {account.phone_number or account.nickname}",
            "destination_id": dest.id, "delay_reason": reason, "eligible_at": eligible})
    for item in result:
        if item["status"] in ("pending", "failed") and item["affiliate_expired"]:
            item["delay_reason"], item["eligible_at"] = "affiliate_expired", None
    return result


async def owned_queue(session, identity, user_id):
    row = await session.scalar(select(PublicationQueue).where(
        PublicationQueue.id == identity, PublicationQueue.user_id == user_id,
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Item da fila não encontrado.")
    return row


@router.patch("/publication-queue/{queue_id}")
async def edit_queue(queue_id: UUID, data: QueueEdit, user: User = Depends(current_user),
                     session: AsyncSession = Depends(get_session)):
    row = await owned_queue(session, queue_id, user.id)
    if row.status in (QueueStatus.processing, QueueStatus.completed):
        raise HTTPException(409, "Este envio está em andamento ou já terminou.")
    if data.plan:
        try:
            scheduled, expires = resolve_plan(data.plan)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        row.scheduled_for, row.expires_at = scheduled, expires
        row.available_at = scheduled or datetime.now(UTC)
    if data.destination_id and data.destination_id != row.destination_id:
        dest = await session.scalar(select(TelegramDestination).where(
            TelegramDestination.id == data.destination_id, TelegramDestination.user_id == user.id,
            TelegramDestination.active.is_(True), TelegramDestination.bot_can_post.is_(True),
        ))
        if not dest:
            wa_dest = await session.scalar(select(WhatsAppDestination).where(
                WhatsAppDestination.id == data.destination_id,
                WhatsAppDestination.user_id == user.id,
                WhatsAppDestination.active.is_(True), WhatsAppDestination.selected.is_(True),
            ))
            if not wa_dest:
                raise HTTPException(422, "Selecione um grupo válido e selecionado para receber ofertas.")
            if row.status != QueueStatus.pending:
                raise HTTPException(409, "Somente envios pendentes podem mudar de canal.")
            # Serialize migrations of this offer, retaining the original queue as history.
            offer = await session.scalar(select(Offer).where(
                Offer.id == row.offer_id, Offer.user_id == user.id).with_for_update())
            duplicate = await session.scalar(select(WhatsAppPublication.id).where(
                WhatsAppPublication.user_id == user.id,
                WhatsAppPublication.offer_id == row.offer_id,
                WhatsAppPublication.group_id == wa_dest.group_id,
                WhatsAppPublication.status.in_(["pending", "processing", "sent"]),
            ))
            if duplicate:
                raise HTTPException(409, "Esta oferta já possui um envio para esse grupo do WhatsApp.")
            if not data.message_text.strip():
                raise HTTPException(422, "Preencha a mensagem.")
            session.add(WhatsAppPublication(
                user_id=user.id, account_id=wa_dest.account_id, destination_id=wa_dest.id,
                group_id=wa_dest.group_id, offer_id=row.offer_id, candidate_id=row.candidate_id,
                request_key=str(row.id), text=data.message_text.strip(),
                scheduled_for=row.scheduled_for or datetime.now(UTC),
                expires_at=row.expires_at, priority=data.priority,
            ))
            row.status = QueueStatus.cancelled
            row.last_error = "Publicação transferida para o WhatsApp."
            await session.commit()
            return {"saved": True, "channel": "whatsapp"}
        duplicate = await session.scalar(select(PublicationQueue.id).where(
            PublicationQueue.offer_id == row.offer_id, PublicationQueue.destination_id == dest.id,
            PublicationQueue.id != row.id,
            PublicationQueue.status.in_([QueueStatus.pending, QueueStatus.processing, QueueStatus.completed]),
        ))
        if duplicate:
            raise HTTPException(409, "Esta oferta já possui um envio para esse grupo.")
        row.destination_id, row.bot_id = dest.id, dest.bot_id
    siblings = (await session.scalars(select(PublicationQueue).where(
        PublicationQueue.offer_id == row.offer_id,
    ).order_by(PublicationQueue.id).with_for_update())).all()
    offer = await session.get(Offer, row.offer_id)
    if data.message_text.strip() != (offer.edited_text or offer.generated_text) and any(item.status in (QueueStatus.processing, QueueStatus.completed) for item in siblings):
        raise HTTPException(409, "Esta mensagem está sendo enviada ou já foi publicada.")
    if not data.message_text.strip():
        raise HTTPException(422, "Preencha a mensagem.")
    offer.edited_text = data.message_text.strip()
    row.priority = data.priority
    await session.commit()
    return {"saved": True}


@router.post("/publication-queue/{queue_id}/action")
async def queue_action(queue_id: UUID, data: QueueAction, user: User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)):
    row = await owned_queue(session, queue_id, user.id)
    if data.action in ("confirm_sent", "confirm_not_sent"):
        now = datetime.now(UTC)
        locked = row.locked_at.replace(tzinfo=UTC) if row.locked_at and row.locked_at.tzinfo is None else row.locked_at
        if row.status != QueueStatus.processing or not locked or now < locked + timedelta(minutes=5):
            raise HTTPException(409, "Aguarde cinco minutos desde o início do envio antes de confirmar o resultado.")
        publication = await session.scalar(select(Publication).where(
            Publication.offer_id == row.offer_id,
            Publication.bot_id == row.bot_id,
            Publication.destination_id == row.destination_id,
            Publication.status == PublicationStatus.sending,
        ).order_by(Publication.created_at.desc()).limit(1).with_for_update())
        if not publication:
            raise HTTPException(409, "A tentativa de envio não foi encontrada. Atualize a fila.")
        if data.action == "confirm_sent":
            publication.status, publication.sent_at = PublicationStatus.sent, now
            publication.error_message = "Recebimento confirmado manualmente no canal."
            row.status, row.last_error = QueueStatus.completed, None
            candidate = await session.get(ProductCandidate, row.candidate_id) if row.candidate_id else None
            if candidate:
                candidate.status = CandidateStatus.published
        else:
            publication.status = PublicationStatus.failed
            publication.error_message = "Usuário conferiu o canal e confirmou que a mensagem não chegou."
            row.status, row.last_error = QueueStatus.failed, publication.error_message
        row.locked_at = None
        await session.commit()
        return {"sent": 0}
    if row.status in (QueueStatus.processing, QueueStatus.completed):
        raise HTTPException(409, "Este envio está em andamento ou já terminou.")
    if data.action in ("send", "retry"):
        offer = await session.get(Offer, row.offer_id)
        product = await session.get(Product, offer.product_id)
        require_valid_link(offer, product.marketplace)
    if data.action == "cancel":
        row.status = QueueStatus.cancelled
    else:
        row.status, row.attempts, row.last_error = QueueStatus.pending, 0, None
        now = datetime.now(UTC)
        expires = row.expires_at.replace(tzinfo=UTC) if row.expires_at and row.expires_at.tzinfo is None else row.expires_at
        if expires and expires <= now:
            raise HTTPException(422, "O prazo desta oferta terminou. Edite o prazo antes de reenviar.")
        scheduled = row.scheduled_for.replace(tzinfo=UTC) if row.scheduled_for and row.scheduled_for.tzinfo is None else row.scheduled_for
        row.available_at = now if data.action == "send" else max(scheduled or now, now)
        if data.action == "send":
            row.scheduled_for = None
    await session.commit()
    sent = 0
    if data.action == "send":
        sent = await process_publication_queue(session, user_id=user.id, queue_ids=[row.id],
                                               link_batch_id=row.link_batch_id, force=True)
    return {"sent": sent}


@router.get("/publishers")
async def publishers(user=Depends(current_user), session=Depends(get_session)):
    bots = (await session.scalars(select(TelegramBot).where(TelegramBot.user_id == user.id))).all()
    accounts = (await session.scalars(select(WhatsAppAccount).where(WhatsAppAccount.user_id == user.id))).all()
    return ([{"id": b.id, "name": b.name, "active": b.active} for b in bots] +
            [{"id": a.id, "name": f"WhatsApp · {a.phone_number or a.nickname}", "active": True, "channel": "whatsapp"} for a in accounts])


@router.get("/destinations")
async def automation_destinations(user=Depends(current_user), session=Depends(get_session)):
    telegram = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user.id, TelegramDestination.active.is_(True)))).all()
    whatsapp = (await session.scalars(select(WhatsAppDestination).where(
        WhatsAppDestination.user_id == user.id, WhatsAppDestination.active.is_(True),
        WhatsAppDestination.selected.is_(True)))).all()
    return ([{"id": d.id, "bot_id": d.bot_id, "name": d.name, "bot_can_post": d.bot_can_post} for d in telegram] +
            [{"id": d.id, "bot_id": d.account_id, "name": d.name, "bot_can_post": True} for d in whatsapp])


class AffiliateLinkEdit(BaseModel):
    affiliate_url: HttpUrl = Field(max_length=2048)
    affiliate_generated_at: AffiliateGeneratedAt
    message_text: str = Field(min_length=20, max_length=1024)


@router.patch("/offers/{offer_id}/affiliate-link")
async def update_affiliate_link(offer_id: UUID, data: AffiliateLinkEdit,
                                user=Depends(current_user), session=Depends(get_session)):
    offer = await session.scalar(select(Offer).where(Offer.id == offer_id, Offer.user_id == user.id))
    if not offer:
        raise HTTPException(404, "Oferta não encontrada.")
    if data.affiliate_generated_at > datetime.now(UTC):
        raise HTTPException(422, "A geração do link não pode estar no futuro.")
    url = str(data.affiliate_url)
    if url not in data.message_text:
        raise HTTPException(422, "Inclua o novo link afiliado no texto da mensagem.")
    telegram_rows = (await session.scalars(select(PublicationQueue).where(
        PublicationQueue.offer_id == offer.id).order_by(PublicationQueue.id).with_for_update()
        .execution_options(populate_existing=True))).all()
    whatsapp_rows = (await session.scalars(select(WhatsAppPublication).where(
        WhatsAppPublication.offer_id == offer.id).order_by(WhatsAppPublication.id).with_for_update()
        .execution_options(populate_existing=True))).all()
    if any(q.status == "processing" for q in [*telegram_rows, *whatsapp_rows]):
        raise HTTPException(409, "Aguarde ou resolva o envio em andamento antes de substituir o link.")
    offer.affiliate_url, offer.affiliate_generated_at = url, data.affiliate_generated_at
    offer.edited_text = data.message_text
    for q in telegram_rows:
        if q.status in (QueueStatus.pending, QueueStatus.failed):
            q.last_error = None
    for q in whatsapp_rows:
        if q.status in ("pending", "failed"):
            q.text, q.error = data.message_text, None
    candidate_ids = {q.candidate_id for q in [*telegram_rows, *whatsapp_rows] if q.candidate_id}
    for candidate in (await session.scalars(select(ProductCandidate).where(
        ProductCandidate.id.in_(candidate_ids), ProductCandidate.user_id == user.id))).all():
        candidate.affiliate_url, candidate.affiliate_generated_at = url, data.affiliate_generated_at
        candidate.message_text = data.message_text
    await session.commit()
    product = await session.get(Product, offer.product_id)
    return {"saved": True, **lifetime(offer, product.marketplace)}
