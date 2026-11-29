import ssl
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings

settings = get_settings()
connection_options = {"ssl": ssl.create_default_context(cafile=str(Path(__file__).resolve().parents[2] / "supabase-ca.crt"))} if settings.app_env == "production" else {}
engine = create_async_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True,
                             connect_args=connection_options,
                             **({"pool_size": 3, "max_overflow": 2} if settings.app_env == "production" else {}))
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session():
    async with SessionLocal() as session:
        yield session
