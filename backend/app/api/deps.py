from uuid import UUID

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.base import User
from app.db.session import get_session


async def current_user(
    access_token: str | None = Cookie(default=None), session: AsyncSession = Depends(get_session)
) -> User:
    if get_settings().app_env == "development" and not access_token:
        user = (
            await session.execute(
                select(User).where(User.is_active.is_(True)).order_by(User.created_at)
            )
        ).scalars().first()
        if user:
            return user
    if not access_token:
        raise HTTPException(401, "Não autenticado")
    try:
        user = await session.get(User, UUID(decode_access_token(access_token)))
    except Exception:
        user = None
    if not user or not user.is_active:
        raise HTTPException(401, "Sessão inválida")
    return user
