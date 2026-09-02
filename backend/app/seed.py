import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import User
from app.db.session import SessionLocal


async def seed():
    s = get_settings()
    async with SessionLocal() as db:
        if not (
            await db.execute(select(User).where(User.email == s.admin_email))
        ).scalar_one_or_none():
            db.add(User(email=s.admin_email, password_hash=hash_password(s.admin_password)))
            await db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
