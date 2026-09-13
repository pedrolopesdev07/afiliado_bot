"""Shared review and publication controls for marketplace offers."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import case, select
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
)
from app.db.session import get_session
from app.schemas import CandidateOut
from app.services.automation import process_publication_queue
from app.services.publication_planning import (
    PublicationPlan,
    PublicationPolicy,
    resolve_plan,
    validate_rhythm_profiles,
)
from app.services.queue_diagnostics import diagnose

router = APIRouter(prefix="/automation", tags=["Central de ofertas"])


class ReviewEdit(BaseModel):
    image_url: HttpUrl | None = Field(default=None, max_length=2048)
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
        bot = await session.scalar(select(TelegramBot).where(
            TelegramBot.id == data.policy.bot_id, TelegramBot.user_id == user.id,
            TelegramBot.active.is_(True),
        ))
        if not bot:
            raise HTTPException(422, "Escolha um bot ativo da sua conta.")
        destinations = (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.id.in_(data.policy.destination_ids),
            TelegramDestination.user_id == user.id, TelegramDestination.bot_id == bot.id,
            TelegramDestination.active.is_(True), TelegramDestination.bot_can_post.is_(True),
        ))).all()
        if len(destinations) != len(data.policy.destination_ids):
            raise HTTPException(422, "Escolha grupos válidos pertencentes ao bot selecionado.")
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
    for key, value in data.model_dump(exclude={"image_url"}).items():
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
    return [{**diagnose(q, batches.get(q.link_batch_id) if q.link_batch_id else settings, policy, bot, dest, history, product),
             "id": q.id, "title": product.title, "marketplace": product.marketplace,
             "destination": dest.name, "message_text": offer.edited_text or offer.generated_text,
             "status": q.status, "error": q.last_error, "priority": q.priority,
             "link_batch_id": q.link_batch_id, "available_at": q.available_at,
             "scheduled_for": q.scheduled_for, "expires_at": q.expires_at,
             "bot_id": bot.id, "bot_name": bot.name, "destination_id": dest.id}
            for q, offer, product, dest, bot in rows]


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
            raise HTTPException(422, "Selecione um grupo válido.")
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
