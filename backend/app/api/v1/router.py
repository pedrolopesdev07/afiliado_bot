import logging
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from app.api.deps import current_user, session_digest
from app.api.v1.aliexpress import router as aliexpress_router
from app.api.v1.automation import router as automation_router
from app.api.v1.link_imports import router as link_imports_router
from app.api.v1.maintenance import router as maintenance_router
from app.api.v1.mercado_livre import router as mercado_livre_router
from app.api.v1.offer_workflow import router as offer_workflow_router
from app.api.v1.shein import router as shein_router
from app.api.v1.whatsapp import router as whatsapp_router
from app.core.config import get_settings
from app.core.security import decrypt_token, encrypt_token, verify_password
from app.db.base import (
    DestinationType,
    Offer,
    OfferStatus,
    Product,
    Publication,
    PublicationStatus,
    TelegramBot,
    TelegramDestination,
    User,
    WhatsAppPublication,
)
from app.db.session import get_session
from app.schemas import (
    BotCreate,
    BotOut,
    BotTestIn,
    DestinationCreate,
    DestinationOut,
    LoginIn,
    OfferCreate,
    OfferImportIn,
    OfferLogOut,
    OfferOut,
    OfferUpdate,
    PublicationCreate,
    PublicationOut,
    UserOut,
)
from app.services.affiliate_lifetime import expired_offer_count, require_valid_link
from app.services.commissions import apply_offer_commission, estimate_commissions
from app.services.copy import CopyGenerator
from app.services.product_audience import QuizAudience, classify_audience, matches_quiz
from app.services.product_import import ProductImporter, ProductImportError
from app.services.telegram import TelegramDeliveryUnknown, TelegramError, TelegramService

router = APIRouter()
telegram = TelegramService()
copy_generator = CopyGenerator()
product_importer = ProductImporter()

router.include_router(maintenance_router)
router.include_router(automation_router)
router.include_router(mercado_livre_router)
router.include_router(aliexpress_router)
router.include_router(shein_router)
router.include_router(link_imports_router)
router.include_router(offer_workflow_router)
router.include_router(whatsapp_router)


@router.post("/auth/login", response_model=UserOut)
async def login(data: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    denied = HTTPException(401, "Credenciais inválidas")
    if settings.admin_email.lower() == "admin@example.com" or data.email.lower() != settings.admin_email.lower():
        raise denied
    user = await session.scalar(select(User).where(
        func.lower(User.email) == settings.admin_email.lower(), User.is_active.is_(True)
    ).with_for_update())
    if not user:
        raise denied
    now = datetime.now(UTC)
    if user.retry_after and user.retry_after.replace(tzinfo=UTC) > now and user.failed_logins >= 5:
        raise HTTPException(429, "Aguarde 15 minutos antes de tentar novamente.")
    if not user.retry_after or user.retry_after.replace(tzinfo=UTC) <= now:
        user.failed_logins = 0
        user.retry_after = now + timedelta(minutes=15)
    valid = await run_in_threadpool(verify_password, data.password, user.password_hash)
    if valid and settings.admin_totp_secret:
        otp = pyotp.TOTP(settings.admin_totp_secret)
        step = otp.timecode(now)
        valid = otp.verify(data.code or "", for_time=now) and step > (user.last_totp_step or 0)
        if valid:
            user.last_totp_step = step
    if not valid:
        user.failed_logins += 1
        await session.commit()
        logging.warning("owner_login_denied")
        raise denied
    token = secrets.token_urlsafe(32)
    user.session_digest = session_digest(token)
    user.session_until = now + timedelta(minutes=settings.access_token_minutes)
    user.failed_logins = 0
    user.retry_after = None
    await session.commit()
    logging.info("owner_login_success")
    response.set_cookie("access_token", token, httponly=True, samesite="strict",
                        secure=settings.app_env == "production", max_age=settings.access_token_minutes * 60)
    return user


@router.post("/auth/logout", status_code=204)
async def logout(response: Response, user=Depends(current_user), session=Depends(get_session)):
    user.session_digest = None
    user.session_until = None
    await session.commit()
    response.delete_cookie("access_token", httponly=True, samesite="strict",
                           secure=get_settings().app_env == "production")


@router.get("/auth/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.post("/bots/test")
async def test_bot(data: BotTestIn, user: User = Depends(current_user)):
    return await telegram.validate_bot_token(data.token)


@router.get("/bots", response_model=list[BotOut])
async def bots(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return (
        await session.scalars(
            select(TelegramBot)
            .where(TelegramBot.user_id == user.id, TelegramBot.active.is_(True))
            .order_by(TelegramBot.created_at.desc())
        )
    ).all()


@router.post("/bots", response_model=BotOut, status_code=201)
async def create_bot(
    data: BotCreate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    info = await telegram.validate_bot_token(data.token)
    bot = TelegramBot(
        user_id=user.id,
        name=data.name,
        telegram_id=info["telegram_id"],
        username=info["username"],
        token_encrypted=encrypt_token(data.token),
    )
    session.add(bot)
    await session.commit()
    await session.refresh(bot)
    return bot


@router.delete("/bots/{bot_id}", status_code=204)
async def delete_bot(
    bot_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    bot = await session.get(TelegramBot, bot_id)
    if not bot or bot.user_id != user.id:
        raise HTTPException(404, "Bot não encontrado")
    bot.active = False
    await session.commit()


@router.post("/bots/{bot_id}/verify", response_model=BotOut)
async def verify_bot(
    bot_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    bot = await session.get(TelegramBot, bot_id)
    if not bot or bot.user_id != user.id or not bot.active:
        raise HTTPException(404, "Bot não encontrado")
    info = await telegram.validate_bot_token(decrypt_token(bot.token_encrypted))
    bot.telegram_id = info["telegram_id"]
    bot.username = info["username"]
    await session.commit()
    await session.refresh(bot)
    return bot


@router.get("/telegram-destinations", response_model=list[DestinationOut])
async def destinations(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return (
        await session.scalars(
            select(TelegramDestination)
            .where(TelegramDestination.user_id == user.id, TelegramDestination.active.is_(True))
            .order_by(TelegramDestination.created_at.desc())
        )
    ).all()


@router.post("/telegram-destinations", response_model=DestinationOut, status_code=201)
async def create_destination(
    data: DestinationCreate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    bot = await session.get(TelegramBot, data.bot_id)
    if not bot or bot.user_id != user.id:
        raise HTTPException(404, "Bot não encontrado")
    info = await telegram.get_chat_info(decrypt_token(bot.token_encrypted), data.chat_id)
    existing = (await session.execute(select(TelegramDestination).where(
        TelegramDestination.bot_id == bot.id,
        TelegramDestination.chat_id == info["chat_id"],
    ))).scalar_one_or_none()
    if existing:
        existing.active = True
        existing.name = data.name or info["name"]
        existing.username = info["username"]
        existing.destination_type = DestinationType(
            info["type"] if info["type"] in DestinationType._value2member_map_ else "group"
        )
        existing.bot_can_post = info["bot_can_post"]
        await session.commit()
        await session.refresh(existing)
        return existing
    dtype = DestinationType(
        info["type"] if info["type"] in DestinationType._value2member_map_ else "group"
    )
    item = TelegramDestination(
        user_id=user.id,
        bot_id=bot.id,
        name=data.name or info["name"],
        chat_id=info["chat_id"],
        username=info["username"],
        destination_type=dtype,
        bot_can_post=info["bot_can_post"],
    )
    session.add(item)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Este canal ou grupo já está conectado a esse bot.") from exc
    await session.refresh(item)
    return item


@router.post("/telegram-destinations/{item_id}/verify", response_model=DestinationOut)
async def verify_destination(
    item_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    item = await session.get(TelegramDestination, item_id)
    bot = await session.get(TelegramBot, item.bot_id) if item else None
    if not item or item.user_id != user.id or not bot:
        raise HTTPException(404, "Destino não encontrado")
    info = await telegram.get_chat_info(decrypt_token(bot.token_encrypted), item.chat_id)
    item.bot_can_post = info["bot_can_post"]
    await session.commit()
    return item


@router.delete("/telegram-destinations/{item_id}", status_code=204)
async def delete_destination(
    item_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    item = await session.get(TelegramDestination, item_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Destino não encontrado")
    item.active = False
    await session.commit()


@router.get("/offers", response_model=list[OfferOut])
async def offers(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
    publico: QuizAudience | None = None, incluir_unissex: bool = True,
):
    items = (
        await session.scalars(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).order_by(Offer.created_at.desc())
        )
    ).all()
    if publico is None:
        return items
    return [item for item in items if matches_quiz(
        classify_audience(item.product.title, item.product.category, item.product.description),
        publico, incluir_unissex,
    )]


@router.get("/logs", response_model=list[OfferLogOut])
async def offer_logs(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    offers_list = (
        await session.scalars(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).order_by(Offer.created_at.desc())
        )
    ).all()
    sent_publications = (
        await session.scalars(
            select(Publication)
            .join(Offer, Offer.id == Publication.offer_id)
            .where(Offer.user_id == user.id)
            .where(Publication.status == PublicationStatus.sent)
            .order_by(Publication.sent_at.desc(), Publication.created_at.desc())
        )
    ).all()
    latest_publication_by_offer = {}
    for publication in sent_publications:
        latest_publication_by_offer.setdefault(publication.offer_id, publication)
    bot_ids = {item.bot_id for item in latest_publication_by_offer.values()}
    destination_ids = {item.destination_id for item in latest_publication_by_offer.values()}
    bots = {
        item.id: item.name
        for item in (await session.scalars(select(TelegramBot).where(TelegramBot.id.in_(bot_ids)))).all()
    } if bot_ids else {}
    destinations = {
        item.id: item.name
        for item in (await session.scalars(select(TelegramDestination).where(
            TelegramDestination.id.in_(destination_ids)
        ))).all()
    } if destination_ids else {}

    return [
        OfferLogOut(
            id=offer.id,
            name=offer.product.title,
            value=offer.price_snapshot,
            status="published"
            if offer.status == OfferStatus.published or offer.id in latest_publication_by_offer
            else "not_published",
            mined_at=offer.created_at,
            posted_at=(latest_publication_by_offer[offer.id].sent_at
                       or latest_publication_by_offer[offer.id].created_at)
            if offer.id in latest_publication_by_offer else None,
            potential_return=offer.estimated_direct_commission,
            bot_id=latest_publication_by_offer[offer.id].bot_id
            if offer.id in latest_publication_by_offer else None,
            bot_name=bots.get(latest_publication_by_offer[offer.id].bot_id)
            if offer.id in latest_publication_by_offer else None,
            destination_id=latest_publication_by_offer[offer.id].destination_id
            if offer.id in latest_publication_by_offer else None,
            destination_name=destinations.get(latest_publication_by_offer[offer.id].destination_id)
            if offer.id in latest_publication_by_offer else None,
        )
        for offer in offers_list
    ]


@router.post("/offers", response_model=OfferOut, status_code=201)
async def create_offer(
    data: OfferCreate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    p = Product(**data.product.model_dump(), product_metadata={})
    session.add(p)
    await session.flush()
    text = copy_generator.generate(p, data.affiliate_url, data.coupon)
    offer = Offer(
        user_id=user.id,
        product_id=p.id,
        affiliate_url=data.affiliate_url,
        affiliate_generated_at=data.affiliate_generated_at,
        price_snapshot=p.price,
        original_price_snapshot=p.original_price,
        discount_snapshot=p.discount_percentage,
        coupon=data.coupon,
        generated_text=text,
        status=OfferStatus.ready,
    )
    session.add(offer)
    await apply_offer_commission(session, offer, p)
    await session.commit()
    return (
        await session.execute(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).where(Offer.id == offer.id)
        )
    ).scalar_one()


@router.post("/offers/import", response_model=OfferOut, status_code=201)
async def import_offer(
    data: OfferImportIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        imported = await product_importer.import_url(data.url)
    except ProductImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    existing = (
        await session.execute(
            select(Product).where(
                Product.marketplace == imported.marketplace,
                Product.external_id == imported.external_id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        for key, value in imported.__dict__.items():
            setattr(existing, key, value)
        product = existing
    else:
        product = Product(**imported.__dict__, product_metadata={})
        session.add(product)
        await session.flush()
    text = copy_generator.generate(product, data.affiliate_url, data.coupon)
    offer = Offer(
        user_id=user.id,
        product_id=product.id,
        affiliate_url=data.affiliate_url,
        affiliate_generated_at=data.affiliate_generated_at,
        price_snapshot=product.price,
        original_price_snapshot=product.original_price,
        discount_snapshot=product.discount_percentage,
        coupon=data.coupon,
        generated_text=text,
        status=OfferStatus.ready,
    )
    session.add(offer)
    await apply_offer_commission(session, offer, product)
    await session.commit()
    return (
        await session.execute(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).where(Offer.id == offer.id)
        )
    ).scalar_one()


@router.patch("/offers/{offer_id}", response_model=OfferOut)
async def update_offer(
    offer_id: UUID,
    data: OfferUpdate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    offer = (
        await session.execute(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).where(Offer.id == offer_id)
        )
    ).scalar_one_or_none()
    if not offer:
        raise HTTPException(404, "Oferta não encontrada")
    offer.edited_text = data.edited_text
    await session.commit()
    return offer


@router.post("/offers/{offer_id}/generate-copy", response_model=OfferOut)
async def regenerate(
    offer_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    offer = (
        await session.execute(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).where(Offer.id == offer_id)
        )
    ).scalar_one_or_none()
    if not offer:
        raise HTTPException(404, "Oferta não encontrada")
    offer.generated_text = copy_generator.generate(offer.product, offer.affiliate_url, offer.coupon)
    offer.edited_text = None
    await session.commit()
    return offer


@router.get("/publications", response_model=list[PublicationOut])
async def publications(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return (
        await session.scalars(select(Publication).join(Offer).where(Offer.user_id == user.id).order_by(Publication.created_at.desc()))
    ).all()


@router.post("/publications/send", response_model=PublicationOut, status_code=201)
async def send_publication(
    data: PublicationCreate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    offer = (
        await session.execute(
            select(Offer).where(Offer.user_id == user.id).options(selectinload(Offer.product)).where(Offer.id == data.offer_id)
        )
    ).scalar_one_or_none()
    bot = await session.get(TelegramBot, data.bot_id)
    dest = await session.get(TelegramDestination, data.destination_id)
    if (
        not offer
        or not bot
        or not dest
        or bot.user_id != user.id
        or dest.user_id != user.id
        or dest.bot_id != bot.id
    ):
        raise HTTPException(400, "Oferta, bot ou destino inválido")
    require_valid_link(offer, offer.product.marketplace)
    pub = Publication(
        offer_id=offer.id,
        bot_id=bot.id,
        destination_id=dest.id,
        text=offer.edited_text or offer.generated_text,
        image_url=offer.product.image_url,
        status=PublicationStatus.sending,
    )
    session.add(pub)
    await session.commit()
    try:
        pub.telegram_message_id = await telegram.send(
            decrypt_token(bot.token_encrypted), dest.chat_id, pub.text, pub.image_url
        )
        pub.status = PublicationStatus.sent
        pub.sent_at = datetime.now(UTC)
        offer.status = OfferStatus.published
    except TelegramDeliveryUnknown as exc:
        pub.error_message = str(exc)
    except TelegramError as exc:
        pub.status = PublicationStatus.failed
        pub.error_message = str(exc)
    await session.commit()
    await session.refresh(pub)
    return pub


@router.get("/dashboard/summary")
async def dashboard(
    days: int = Query(default=7),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    if days not in {1, 7, 15, 30, 365}:
        raise HTTPException(422, "Período inválido. Use 1, 7, 15, 30 ou 365 dias.")

    cutoff = datetime.now(UTC) - timedelta(days=days)
    sent_publications = union_all(
        select(
            Publication.offer_id.label("offer_id"),
            Publication.sent_at.label("sent_at"),
        )
        .join(Offer, Offer.id == Publication.offer_id)
        .join(TelegramBot, TelegramBot.id == Publication.bot_id)
        .where(
            TelegramBot.user_id == user.id,
            Publication.status == PublicationStatus.sent,
        ),
        select(
            WhatsAppPublication.offer_id.label("offer_id"),
            WhatsAppPublication.sent_at.label("sent_at"),
        ).where(
            WhatsAppPublication.user_id == user.id,
            WhatsAppPublication.status == "sent",
        ),
    ).subquery()
    publication_count = await session.scalar(
        select(func.count()).select_from(sent_publications).where(
            sent_publications.c.sent_at >= cutoff
        )
    )
    sent_offers = (
        select(sent_publications.c.offer_id.label("offer_id"))
        .where(sent_publications.c.sent_at >= cutoff)
        .distinct()
        .subquery()
    )
    offer_commissions = (
        await session.execute(
            select(
                Offer.estimated_direct_commission,
                Offer.price_snapshot,
                Product.marketplace,
                Product.title,
                Product.category,
            )
            .join(Product, Product.id == Offer.product_id)
            .join(sent_offers, sent_offers.c.offer_id == Offer.id)
        )
    ).all()
    potential_commission = Decimal("0.00")
    missing_mercado_livre = []
    unestimated_offers = 0
    for commission, price, marketplace, title, category in offer_commissions:
        if commission is not None:
            potential_commission += commission
        elif marketplace == "mercado_livre":
            missing_mercado_livre.append((price, title, category))
        else:
            unestimated_offers += 1
    estimates = await estimate_commissions(session, missing_mercado_livre)
    potential_commission += sum(
        (estimate.direct_value for estimate in estimates), Decimal("0.00")
    )

    async def count(stmt):
        return await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    return {
        "expired_offers": await expired_offer_count(session, user.id),
        "period_days": days,
        "bots": await count(select(TelegramBot.id).where(TelegramBot.user_id == user.id)),
        "destinations": await count(select(TelegramDestination.id).where(TelegramDestination.user_id == user.id)),
        "offers": await session.scalar(select(func.count()).select_from(sent_offers)) or 0,
        "publications": publication_count,
        "potential_commission": potential_commission,
        "unestimated_offers": unestimated_offers,
    }
