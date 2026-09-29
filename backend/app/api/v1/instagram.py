"""Instagram connection, rules and signed public callbacks."""
import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.config import get_settings
from app.core.security import encrypt_token
from app.db.base import InstagramAccount, InstagramOAuthState, InstagramReply, InstagramRule, User
from app.db.session import get_session
from app.services.affiliate_lifetime import AffiliateGeneratedAt, aware
from app.services.instagram import (
    SCOPES,
    InstagramClient,
    InstagramError,
    configuration,
    matches,
    normalized,
    receive_comments,
    render_message,
    verify_signature,
)

router = APIRouter(prefix="/instagram", tags=["Instagram"])
STATE_COOKIE = "instagram_oauth_state"
CALLBACK_PATH = "/api/v1/instagram/oauth/callback"


async def owned_account(session, user, identity, connected=False):
    account = await session.scalar(select(InstagramAccount).where(
        InstagramAccount.id == identity, InstagramAccount.user_id == user.id))
    if not account:
        raise HTTPException(404, "Conta não encontrada.")
    if connected and (account.status != "connected" or aware(account.token_expires_at) <= datetime.now(UTC)):
        raise HTTPException(409, "Reconecte sua conta do Instagram.")
    return account


@router.get("/configuration")
async def config(_: User = Depends(current_user)):
    return configuration()


@router.post("/connect")
async def connect(response: Response, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if not configuration()["configured"]:
        raise HTTPException(409, "Configure as credenciais Instagram e a URL HTTPS no backend.")
    nonce = secrets.token_urlsafe(32)
    session.add(InstagramOAuthState(state_hash=hashlib.sha256(nonce.encode()).hexdigest(), user_id=user.id,
                                    expires_at=datetime.now(UTC) + timedelta(minutes=10)))
    await session.commit()
    response.set_cookie(STATE_COOKIE, nonce, httponly=True, secure=True, samesite="lax", max_age=600, path=CALLBACK_PATH)
    return {"url": "https://www.instagram.com/oauth/authorize?" + urlencode({
        "client_id": get_settings().instagram_app_id, "redirect_uri": configuration()["callback_url"],
        "response_type": "code", "scope": ",".join(SCOPES), "state": nonce,
    })}


@router.get("/oauth/callback")
async def callback(request: Request, state: str = "", code: str = "", error: str = "",
                   session: AsyncSession = Depends(get_session)):
    cookie = request.cookies.get(STATE_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state) or not cookie or not secrets.compare_digest(state, cookie):
        raise HTTPException(400, "Login inválido ou iniciado em outro navegador. Conecte novamente.")
    record = await session.scalar(select(InstagramOAuthState).where(
        InstagramOAuthState.state_hash == hashlib.sha256(state.encode()).hexdigest(),
    ).with_for_update())
    if not record or aware(record.expires_at) <= datetime.now(UTC):
        raise HTTPException(400, "Login expirado ou já utilizado.")
    user_id = record.user_id
    await session.delete(record)
    await session.commit()
    outcome = "cancelled" if error else "connected"
    if not error:
        try:
            if not code:
                raise InstagramError("Código ausente.")
            client = InstagramClient()
            token, expires, profile, oauth_id = await client.exchange(code)
            ig_id = str(profile["user_id"])
            account = await session.scalar(select(InstagramAccount).where(InstagramAccount.ig_id == ig_id).with_for_update())
            if account and account.user_id != user_id:
                raise InstagramError("Conta já conectada a outro usuário.")
            user = await session.get(User, user_id)
            if not user or not user.is_active:
                raise InstagramError("Usuário inativo.")
            await client.subscribe(ig_id, token)
            now = datetime.now(UTC)
            values = dict(username=profile["username"], oauth_user_id=oauth_id, token_encrypted=encrypt_token(token),
                          token_expires_at=now + timedelta(seconds=int(expires)), token_refreshed_at=now,
                          status="connected", error=None)
            if account:
                for key, value in values.items():
                    setattr(account, key, value)
            else:
                session.add(InstagramAccount(user_id=user_id, ig_id=ig_id, **values))
            await session.commit()
        except (InstagramError, IntegrityError, KeyError, ValueError):
            await session.rollback()
            outcome = "error"
    response = RedirectResponse(get_settings().frontend_url.rstrip("/") + "/instagram?connection=" + outcome, status_code=303)
    response.delete_cookie(STATE_COOKIE, path=CALLBACK_PATH)
    return response


@router.get("/accounts")
async def accounts(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(InstagramAccount).where(InstagramAccount.user_id == user.id))).all()
    return [{"id": a.id, "username": a.username, "status": a.status,
             "token_expires_at": a.token_expires_at, "error": a.error,
             "last_webhook_at": a.last_webhook_at} for a in rows]


@router.delete("/accounts/{identity}", status_code=204)
async def disconnect(identity: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    account = await owned_account(session, user, identity)
    account.status, account.token_encrypted = "disconnected", ""
    await session.execute(update(InstagramRule).where(InstagramRule.account_id == identity).values(active=False))
    await session.execute(update(InstagramReply).where(InstagramReply.account_id == identity,
        InstagramReply.status == "pending").values(status="cancelled", error="Conta desconectada."))
    await session.commit()


@router.get("/accounts/{identity}/media")
async def media(identity: UUID, after: str | None = Query(default=None, max_length=2048),
                user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    account = await owned_account(session, user, identity, connected=True)
    try:
        return await InstagramClient().media(account, after)
    except InstagramError as exc:
        raise HTTPException(502, str(exc)) from exc


class RuleIn(BaseModel):
    account_id: UUID
    name: str = Field(min_length=2, max_length=150)
    media_id: str = Field(pattern=r"^\d{1,100}$")
    keywords: list[str] = Field(min_length=1, max_length=20)
    match_mode: Literal["word", "exact"] = "word"
    message_template: str = Field(min_length=6, max_length=1000)
    offer_id: UUID | None = None
    link_url: HttpUrl | None = Field(default=None, max_length=2048)
    marketplace: Literal["manual", "shopee", "mercado_livre", "aliexpress"] = "manual"
    affiliate_generated_at: AffiliateGeneratedAt | None = None
    active: bool = False

    @model_validator(mode="after")
    def valid_rule(self):
        self.keywords = list(dict.fromkeys(normalized(word) for word in self.keywords))
        if any(not word or len(word) > 100 for word in self.keywords):
            raise ValueError("Cada palavra/frase deve ter entre 1 e 100 caracteres.")
        if not self.name.strip() or "{link}" not in self.message_template:
            raise ValueError("Preencha o nome e inclua {link} na mensagem.")
        if bool(self.offer_id) == bool(self.link_url):
            raise ValueError("Selecione uma oferta OU informe um link.")
        if self.link_url and self.link_url.scheme != "https":
            raise ValueError("Use um link HTTPS.")
        if self.link_url and self.marketplace in {"shopee", "mercado_livre"} and not self.affiliate_generated_at:
            raise ValueError("Informe a data de geração do link afiliado.")
        return self


def rule_out(rule):
    return {key: getattr(rule, key) for key in (
        "id", "account_id", "name", "media_id", "media_label", "keywords", "match_mode", "message_template",
        "offer_id", "link_url", "marketplace", "affiliate_generated_at", "active",
    )}


@router.get("/rules")
async def rules(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(InstagramRule).where(
        InstagramRule.user_id == user.id, InstagramRule.deleted.is_(False)).order_by(InstagramRule.created_at.desc()))).all()
    return [rule_out(rule) for rule in rows]


async def save_rule(data, user, session, rule=None):
    account = await owned_account(session, user, data.account_id, connected=True)
    label = rule.media_label if rule else ""
    if not rule or rule.media_id != data.media_id or rule.account_id != data.account_id:
        try:
            found = await InstagramClient().owned_media(account, data.media_id)
            label = (found.get("caption") or found.get("permalink") or data.media_id)[:500]
        except InstagramError as exc:
            raise HTTPException(422, str(exc)) from exc
    values = data.model_dump(exclude={"link_url"})
    values["link_url"] = str(data.link_url) if data.link_url else None
    if rule is None:
        rule = InstagramRule(user_id=user.id, media_label=label, **values)
    else:
        for key, value in values.items():
            setattr(rule, key, value)
        rule.media_label = label
    # Validate ownership, link age and final message before activation or saving.
    await render_message(session, rule)
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule_out(rule)


@router.post("/rules", status_code=201)
async def create_rule(data: RuleIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await save_rule(data, user, session)


@router.put("/rules/{identity}")
async def edit_rule(identity: UUID, data: RuleIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rule = await session.scalar(select(InstagramRule).where(
        InstagramRule.id == identity, InstagramRule.user_id == user.id, InstagramRule.deleted.is_(False)))
    if not rule:
        raise HTTPException(404, "Regra não encontrada.")
    return await save_rule(data, user, session, rule)


class ActiveIn(BaseModel):
    active: bool


@router.patch("/rules/{identity}")
async def toggle_rule(identity: UUID, data: ActiveIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rule = await session.scalar(select(InstagramRule).where(InstagramRule.id == identity,
        InstagramRule.user_id == user.id, InstagramRule.deleted.is_(False)))
    if not rule:
        raise HTTPException(404, "Regra não encontrada.")
    if data.active:
        await owned_account(session, user, rule.account_id, connected=True)
        await render_message(session, rule)
    else:
        await session.execute(update(InstagramReply).where(InstagramReply.rule_id == rule.id,
            InstagramReply.status == "pending").values(status="cancelled", error="Regra pausada."))
    rule.active = data.active
    await session.commit()
    return rule_out(rule)


@router.delete("/rules/{identity}", status_code=204)
async def remove_rule(identity: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await toggle_rule(identity, ActiveIn(active=False), user, session)
    await session.execute(update(InstagramRule).where(InstagramRule.id == identity,
        InstagramRule.user_id == user.id).values(deleted=True))
    await session.commit()


class PreviewIn(BaseModel):
    rule: RuleIn
    comment: str = Field(min_length=1, max_length=10000)


@router.post("/preview")
async def preview(data: PreviewIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await owned_account(session, user, data.rule.account_id)
    rule = InstagramRule(user_id=user.id, **data.rule.model_dump(exclude={"link_url"}),
                         link_url=str(data.rule.link_url) if data.rule.link_url else None)
    return {"matches": matches(data.comment, rule.keywords, rule.match_mode),
            "message": await render_message(session, rule)}


@router.get("/replies")
async def replies(before: datetime | None = None, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    query = select(InstagramReply).where(InstagramReply.user_id == user.id)
    if before:
        query = query.where(InstagramReply.created_at < before)
    rows = (await session.scalars(query.order_by(InstagramReply.created_at.desc()).limit(100))).all()
    return [{key: getattr(item, key) for key in ("id", "account_id", "rule_id", "comment_id", "comment_text",
            "message_text", "status", "error", "created_at", "sent_at", "message_id")} for item in rows]


@router.get("/webhook")
async def verify_webhook(request: Request):
    query = request.query_params
    secret = get_settings().instagram_webhook_verify_token
    if not secret or query.get("hub.mode") != "subscribe" or not secrets.compare_digest(query.get("hub.verify_token", ""), secret):
        raise HTTPException(403, "Verificação inválida.")
    return PlainTextResponse(query.get("hub.challenge", ""))


@router.post("/webhook")
async def webhook(request: Request, session: AsyncSession = Depends(get_session)):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 2 * 1024 * 1024:
            raise HTTPException(413, "Notificação muito grande.")
    if not verify_signature(bytes(body), request.headers.get("x-hub-signature-256"), get_settings().instagram_app_secret):
        raise HTTPException(403, "Assinatura inválida.")
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get("entry", []), list):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, "Notificação inválida.") from None
    await receive_comments(session, payload)
    # The worker consumes persisted jobs; no external API calls delay acknowledgement.
    return {"received": True}


def signed_user(value):
    secret = get_settings().instagram_app_secret
    try:
        signature, encoded = value.split(".", 1)
        def decode(s):
            return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        expected = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest()
        data = json.loads(decode(encoded))
        if not secret or not hmac.compare_digest(decode(signature), expected) or data.get("algorithm", "").upper() != "HMAC-SHA256":
            raise ValueError()
        return str(data["user_id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(403, "Solicitação inválida.") from None


async def erase_account_data(request, session):
    form = await request.form()
    identity = signed_user(str(form.get("signed_request", "")))
    rows = (await session.scalars(select(InstagramAccount).where(
        (InstagramAccount.oauth_user_id == identity) | (InstagramAccount.ig_id == identity)))).all()
    for account in rows:
        await session.execute(delete(InstagramReply).where(InstagramReply.account_id == account.id))
        await session.execute(delete(InstagramRule).where(InstagramRule.account_id == account.id))
        await session.delete(account)
    await session.commit()


@router.post("/deauthorize")
async def deauthorize(request: Request, session: AsyncSession = Depends(get_session)):
    await erase_account_data(request, session)
    return {"success": True}


@router.post("/data-deletion")
async def data_deletion(request: Request, session: AsyncSession = Depends(get_session)):
    await erase_account_data(request, session)
    code = secrets.token_hex(16)
    signature = hmac.new(get_settings().instagram_app_secret.encode(), code.encode(), hashlib.sha256).hexdigest()
    receipt = code + "." + signature
    return {"url": get_settings().instagram_public_url.rstrip("/") + "/api/v1/instagram/deletion-status?code=" + receipt,
            "confirmation_code": receipt}


@router.get("/deletion-status")
async def deletion_status(code: str):
    parts = code.split(".")
    secret = get_settings().instagram_app_secret
    if len(parts) != 2 or not secret or not hmac.compare_digest(parts[1], hmac.new(secret.encode(), parts[0].encode(), hashlib.sha256).hexdigest()):
        raise HTTPException(404, "Comprovante não encontrado.")
    return PlainTextResponse("Os dados da integração Instagram foram removidos do OfertaBot.")
