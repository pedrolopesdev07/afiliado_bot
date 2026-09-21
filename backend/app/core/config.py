from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/telegram_offers"
    frontend_url: str = "http://localhost:3000"
    jwt_secret: str = "development-secret-change-me-32-chars"
    telegram_token_encryption_key: str = ""
    admin_email: str = "admin@example.com"
    admin_password: str = "change-me-now"
    access_token_minutes: int = 30
    recent_phrase_window: int = 20
    redis_url: str = "redis://redis:6379/0"
    shopee_app_id: str = ""
    shopee_secret: str = ""
    shopee_api_url: str = "https://open-api.affiliate.shopee.com.br/graphql"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: int = 45
    whatsapp_bridge_url: str = "http://whatsapp:3100"
    whatsapp_bridge_token: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url", mode="before")
    @classmethod
    def use_async_postgres_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
