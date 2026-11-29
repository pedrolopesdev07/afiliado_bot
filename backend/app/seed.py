import asyncio

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import User
from app.db.session import SessionLocal


async def seed():
    s = get_settings()
    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(func.lower(User.email) == s.admin_email.lower()))
        if user is None and s.adopt_legacy_owner and s.admin_password_hash:
            count = await db.scalar(select(func.count()).select_from(User))
            if count == 1:
                user = await db.scalar(select(User).where(User.email == "admin@example.com"))
                if user:
                    user.email = s.admin_email.lower()
        if user is None:
            if not s.admin_password_hash and (len(s.admin_password) < 16 or s.admin_email == "admin@example.com"):
                raise RuntimeError("Configure as credenciais do proprietário antes de iniciar.")
            db.add(User(email=s.admin_email.lower(), password_hash=s.admin_password_hash or hash_password(s.admin_password)))
        elif s.admin_password_hash and user.password_hash != s.admin_password_hash:
            user.password_hash = s.admin_password_hash
            user.session_digest = None
            user.session_until = None
        await db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
