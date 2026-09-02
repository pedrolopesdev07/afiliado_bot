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
    mercado_livre_client_id: str = ""
    mercado_livre_client_secret: str = ""
    mercado_livre_redirect_uri: str = "http://localhost:8000/api/v1/marketplaces/mercado-livre/callback"
    shopee_app_id: str = ""
    shopee_secret: str = ""
    shopee_api_url: str = "https://open-api.affiliate.shopee.com.br/graphql"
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
