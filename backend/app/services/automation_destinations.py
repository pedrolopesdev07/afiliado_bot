"""Owned destinations available to the shared automation controls."""
from sqlalchemy import select

from app.db.base import TelegramDestination, WhatsAppAccount, WhatsAppDestination


async def selected_destinations(session, user_id, ids):
    telegram = (await session.scalars(select(TelegramDestination).where(
        TelegramDestination.user_id == user_id, TelegramDestination.id.in_(ids),
        TelegramDestination.active.is_(True), TelegramDestination.bot_can_post.is_(True),
    ))).all()
    whatsapp = (await session.scalars(select(WhatsAppDestination).join(
        WhatsAppAccount, WhatsAppAccount.id == WhatsAppDestination.account_id).where(
        WhatsAppDestination.user_id == user_id, WhatsAppDestination.id.in_(ids),
        WhatsAppDestination.active.is_(True), WhatsAppDestination.selected.is_(True),
        WhatsAppAccount.user_id == user_id,
    ))).all()
    return [*telegram, *whatsapp]
