from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.core.config import get_settings

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def create_access_token(subject: str) -> str:
    settings = get_settings()
    expires = datetime.now(UTC) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": subject, "exp": expires}, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> str:
    return str(jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])["sub"])


def _fernet() -> Fernet:
    configured = get_settings().telegram_token_encryption_key
    if configured:
        return Fernet(configured.encode())
    if get_settings().app_env == "production":
        raise RuntimeError("TELEGRAM_TOKEN_ENCRYPTION_KEY is required in production")
    return Fernet(urlsafe_b64encode(sha256(get_settings().jwt_secret.encode()).digest()))


def encrypt_token(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_token(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Token could not be decrypted") from exc
