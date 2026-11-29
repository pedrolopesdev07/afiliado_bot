import base64
import os
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/telegram_offers"
    frontend_url: str = "http://localhost:3000"
    jwt_secret: str = "development-secret-change-me-32-chars"
    telegram_token_encryption_key: str = ""
    admin_email: str = "admin@example.com"
    admin_password: str = ""
    adopt_legacy_owner: bool = False
    admin_password_hash: str = ""
    admin_totp_secret: str = ""
    access_token_minutes: int = Field(default=30, ge=1, le=120)
    recent_phrase_window: int = 20
    redis_url: str = "redis://redis:6379/0"
    shopee_app_id: str = ""
    shopee_secret: str = ""
    shopee_api_url: str = "https://open-api.affiliate.shopee.com.br/graphql"
    whatsapp_bridge_url: str = "http://whatsapp:3100"
    whatsapp_bridge_token: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    @model_validator(mode="after")
    def validate_production(self):
        if os.getenv("RENDER") == "true" and self.app_env != "production":
            raise ValueError("Render requer APP_ENV=production.")
        if self.app_env != "production":
            return self
        origin = urlsplit(self.frontend_url)
        if origin.scheme != "https" or not origin.hostname or origin.path or origin.query or origin.fragment or origin.username:
            raise ValueError("Configure FRONTEND_URL com a origem HTTPS do painel.")
        if self.admin_email == "admin@example.com" or "@" not in self.admin_email:
            raise ValueError("Configure ADMIN_EMAIL.")
        if not self.admin_password_hash.startswith("$argon2id$"):
            raise ValueError("Configure ADMIN_PASSWORD_HASH com Argon2id.")
        if len(base64.b32decode(self.admin_totp_secret)) < 20:
            raise ValueError("Configure ADMIN_TOTP_SECRET.")
        Fernet(self.telegram_token_encryption_key.encode())
        return self

    @field_validator("database_url", mode="before")
    @classmethod
    def use_async_postgres_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
