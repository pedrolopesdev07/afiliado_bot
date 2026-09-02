from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decrypt_token, encrypt_token
from app.db.base import MercadoLivreCredential


class MercadoLivreAuthError(Exception):
    pass


def authorization_url(user_id: str) -> str:
    settings = get_settings()
    if not settings.mercado_livre_client_id or not settings.mercado_livre_client_secret:
        raise MercadoLivreAuthError("Configure as credenciais da aplicação Mercado Livre.")
    state = jwt.encode(
        {"sub": user_id, "purpose": "meli_oauth", "exp": datetime.now(UTC) + timedelta(minutes=10)},
        settings.jwt_secret,
        algorithm="HS256",
    )
    return "https://auth.mercadolivre.com.br/authorization?" + urlencode(
        {"response_type": "code", "client_id": settings.mercado_livre_client_id,
         "redirect_uri": settings.mercado_livre_redirect_uri, "state": state}
    )


def validate_state(state: str) -> str:
    try:
        payload = jwt.decode(state, get_settings().jwt_secret, algorithms=["HS256"])
        if payload.get("purpose") != "meli_oauth":
            raise ValueError
        return str(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise MercadoLivreAuthError("Estado OAuth inválido ou expirado.") from exc


async def _token_request(data: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                "https://api.mercadolibre.com/oauth/token", data=data,
                headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise MercadoLivreAuthError("Não foi possível autorizar a conta Mercado Livre.") from exc


async def exchange_code(code: str) -> dict:
    settings = get_settings()
    return await _token_request({"grant_type": "authorization_code",
        "client_id": settings.mercado_livre_client_id,
        "client_secret": settings.mercado_livre_client_secret, "code": code,
        "redirect_uri": settings.mercado_livre_redirect_uri})


async def save_credential(session: AsyncSession, user_id, payload: dict) -> MercadoLivreCredential:
    credential = (await session.execute(select(MercadoLivreCredential).where(
        MercadoLivreCredential.user_id == user_id))).scalar_one_or_none()
    values = {"external_user_id": str(payload["user_id"]),
        "access_token_encrypted": encrypt_token(payload["access_token"]),
        "refresh_token_encrypted": encrypt_token(payload["refresh_token"]),
        "expires_at": datetime.now(UTC) + timedelta(seconds=int(payload.get("expires_in", 21600)) - 60)}
    if credential:
        for key, value in values.items():
            setattr(credential, key, value)
    else:
        credential = MercadoLivreCredential(user_id=user_id, **values)
        session.add(credential)
    await session.commit()
    await session.refresh(credential)
    return credential


async def access_token_for(session: AsyncSession, user_id) -> str:
    credential = (await session.execute(select(MercadoLivreCredential).where(
        MercadoLivreCredential.user_id == user_id).with_for_update())).scalar_one_or_none()
    if not credential:
        raise MercadoLivreAuthError("Conecte sua conta Mercado Livre antes de executar o scanner.")
    expires_at = credential.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at > datetime.now(UTC):
        return decrypt_token(credential.access_token_encrypted)
    settings = get_settings()
    payload = await _token_request({"grant_type": "refresh_token",
        "client_id": settings.mercado_livre_client_id,
        "client_secret": settings.mercado_livre_client_secret,
        "refresh_token": decrypt_token(credential.refresh_token_encrypted)})
    await save_credential(session, user_id, payload)
    return payload["access_token"]
