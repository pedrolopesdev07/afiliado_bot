from datetime import UTC, datetime
from hashlib import sha256

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import User
from app.db.session import get_session


def session_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


async def current_user(
    access_token: str | None = Cookie(default=None), session: AsyncSession = Depends(get_session)
) -> User:
    if not access_token or len(access_token) != 43:
        raise HTTPException(401, "Não autenticado")
    user = await session.scalar(select(User).where(
        func.lower(User.email) == get_settings().admin_email.lower(),
        User.is_active.is_(True),
        User.session_digest == session_digest(access_token),
        User.session_until > datetime.now(UTC),
    ))
    if not user:
        raise HTTPException(401, "Sessão inválida")
    return user
