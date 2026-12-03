from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db_tls import connection_options

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args=connection_options(settings.app_env),
    **({"pool_size": 3, "max_overflow": 2} if settings.app_env == "production" else {}),
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session():
    async with SessionLocal() as session:
        yield session
