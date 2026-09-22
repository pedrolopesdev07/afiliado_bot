"""User-defined publication deadlines, measured from affiliate link generation."""
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import HTTPException
from pydantic import AfterValidator, AwareDatetime
from sqlalchemy import select, union

from app.db.base import Offer, Product, PublicationQueue, WhatsAppPublication

LIFETIMES = {"shopee": timedelta(days=7), "mercado_livre": timedelta(hours=24)}
EXPIRED_MESSAGE = "Link afiliado expirado. Gere um novo link e atualize a data de geração antes de enviar."


def past_generation(value):
    if value > datetime.now(UTC):
        raise ValueError("A geração do link não pode estar no futuro.")
    return value


AffiliateGeneratedAt = Annotated[AwareDatetime, AfterValidator(past_generation)]


def aware(value):
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def lifetime(item, marketplace, now=None):
    now = now or datetime.now(UTC)
    duration = LIFETIMES.get(marketplace)
    explicit = getattr(item, "affiliate_generated_at", None)
    generated = aware(explicit or getattr(item, "affiliate_registered_at", None) or getattr(item, "created_at", None))
    expires = generated + duration if generated and duration and item.affiliate_url else None
    return {"affiliate_generated_at": generated, "affiliate_expires_at": expires,
            "affiliate_date_estimated": explicit is None,
            "affiliate_expired": bool(expires and expires <= now)}


def require_valid_link(offer, marketplace, now=None):
    if lifetime(offer, marketplace, now)["affiliate_expired"]:
        raise HTTPException(409, EXPIRED_MESSAGE)


async def queued_offers(session, user_id):
    ids = union(
        select(PublicationQueue.offer_id).where(PublicationQueue.user_id == user_id,
            PublicationQueue.status.in_(["pending", "failed"])),
        select(WhatsAppPublication.offer_id).where(WhatsAppPublication.user_id == user_id,
            WhatsAppPublication.status.in_(["pending", "failed"])),
    )
    return (await session.execute(select(Offer, Product).join(Product, Product.id == Offer.product_id)
        .where(Offer.user_id == user_id, Offer.id.in_(ids)))).all()


async def expired_offer_count(session, user_id):
    now = datetime.now(UTC)
    return sum(lifetime(offer, product.marketplace, now)["affiliate_expired"]
               for offer, product in await queued_offers(session, user_id))
