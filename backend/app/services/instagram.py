"""Official Instagram Login and one private reply per comment."""
import hashlib
import hmac
import re
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.core.security import decrypt_token, encrypt_token
from app.db.base import (
    InstagramAccount,
    InstagramOAuthState,
    InstagramReply,
    InstagramRule,
    Offer,
    Product,
)
from app.services.affiliate_lifetime import aware, require_valid_link

SCOPES = ("instagram_business_basic", "instagram_business_manage_comments")


class InstagramError(Exception):
    def __init__(self, message, *, unknown=False, retryable=False):
        super().__init__(message)
        self.unknown = unknown
        self.retryable = retryable


def configuration():
    settings = get_settings()
    base = settings.instagram_public_url.rstrip("/")
    ready = bool(settings.instagram_app_id and settings.instagram_app_secret
                 and settings.instagram_webhook_verify_token and base.startswith("https://")
                 and re.fullmatch(r"v\d+\.\d+", settings.instagram_api_version))
    return {"configured": ready, "callback_url": f"{base}/api/v1/instagram/oauth/callback" if base else "",
            "webhook_url": f"{base}/api/v1/instagram/webhook" if base else "",
            "deauthorize_url": f"{base}/api/v1/instagram/deauthorize" if base else "",
            "data_deletion_url": f"{base}/api/v1/instagram/data-deletion" if base else ""}


def normalized(value):
    text = "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))
    return " ".join(text.split())


def matches(text, keywords, mode="word"):
    text = normalized(text)
    for keyword in keywords:
        keyword = normalized(keyword)
        if keyword and (text == keyword if mode == "exact"
                        else re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", text)):
            return True
    return False


def verify_signature(raw, signature, secret):
    return bool(secret and signature and re.fullmatch(r"sha256=[0-9a-f]{64}", signature) and hmac.compare_digest(
        "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), signature))


class InstagramClient:
    async def request(self, method, path, token=None, *, params=None, data=None, json=None, sending=False):
        settings = get_settings()
        url = (path if path.startswith("https://") else
               f"https://graph.instagram.com/{settings.instagram_api_version}/{path}")
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                response = await client.request(method, url, params=params, data=data, json=json,
                    headers={"Authorization": f"Bearer {token}"} if token else {})
            try:
                result = response.json()
            except ValueError:
                raise InstagramError("Resposta inválida da Meta.", unknown=sending) from None
            error = result.get("error") or result.get("error_type") if isinstance(result, dict) else True
            if response.is_error or error:
                code = error.get("code") if isinstance(error, dict) else None
                retryable = response.status_code == 429 or code in {4, 17, 32, 613}
                raise InstagramError(
                    f"Meta recusou a operação (HTTP {response.status_code}, código {code or 'indisponível'}). Confira permissões e conexão.",
                    unknown=sending and response.status_code >= 500,
                    retryable=(retryable and response.status_code < 500) or (not sending and response.status_code >= 500),
                )
            if not isinstance(result, dict):
                raise InstagramError("Resposta inesperada da Meta.", unknown=sending)
            return result
        except httpx.HTTPError:
            raise InstagramError("Não foi possível confirmar a resposta da Meta.", unknown=sending, retryable=not sending) from None

    async def exchange(self, code):
        s = get_settings()
        result = await self.request("POST", "https://api.instagram.com/oauth/access_token", data={
            "client_id": s.instagram_app_id, "client_secret": s.instagram_app_secret,
            "grant_type": "authorization_code", "redirect_uri": configuration()["callback_url"], "code": code,
        })
        short = result.get("data", [result])[0]
        permissions = short.get("permissions", [])
        if isinstance(permissions, str):
            permissions = permissions.split(",")
        if not short.get("access_token") or not set(SCOPES).issubset(permissions):
            raise InstagramError("Autorize o acesso básico e o gerenciamento de comentários.")
        long = await self.request("GET", "https://graph.instagram.com/access_token", params={
            "grant_type": "ig_exchange_token", "client_secret": s.instagram_app_secret,
            "access_token": short["access_token"],
        })
        token = long.get("access_token")
        if not token or not long.get("expires_in"):
            raise InstagramError("A Meta não retornou um token de longa duração válido.")
        profile = await self.request("GET", "me", token, params={"fields": "user_id,username"})
        if not profile.get("user_id") or not profile.get("username"):
            raise InstagramError("Não foi possível identificar a conta profissional.")
        return token, long["expires_in"], profile, str(short["user_id"])

    async def subscribe(self, ig_id, token):
        result = await self.request("POST", f"{ig_id}/subscribed_apps", token,
                                    data={"subscribed_fields": "comments"})
        if result.get("success") is not True:
            raise InstagramError("A Meta não confirmou a inscrição nos comentários.")

    async def media(self, account, after=None):
        params = {"fields": "id,caption,media_type,media_product_type,permalink,thumbnail_url,media_url",
                  "limit": 50}
        if after:
            params["after"] = after
        result = await self.request("GET", f"{account.ig_id}/media", decrypt_token(account.token_encrypted), params=params)
        return {"items": [item for item in result.get("data", [])
                          if item.get("media_product_type") not in {"STORY", "LIVE"}],
                "after": ((result.get("paging") or {}).get("cursors") or {}).get("after")
                if (result.get("paging") or {}).get("next") else None}

    async def owned_media(self, account, media_id):
        # Use the account's collection instead of trusting a user-supplied media ID.
        after = None
        for _ in range(20):
            page = await self.media(account, after)
            for item in page["items"]:
                if str(item["id"]) == media_id:
                    return item
            after = page["after"]
            if not after:
                break
        raise InstagramError("Post/Reel não encontrado entre as mídias dessa conta.")

    async def comment(self, account, comment_id):
        return await self.request("GET", comment_id, decrypt_token(account.token_encrypted),
                                  params={"fields": "id,text,timestamp,media"})

    async def send(self, account, comment_id, text):
        result = await self.request("POST", f"{account.ig_id}/messages", decrypt_token(account.token_encrypted),
            json={"recipient": {"comment_id": comment_id}, "message": {"text": text}}, sending=True)
        if not result.get("message_id"):
            raise InstagramError("Envio sem confirmação. Confira o Instagram antes de qualquer ação.", unknown=True)
        return str(result["message_id"])


async def render_message(session, rule):
    if rule.offer_id:
        pair = (await session.execute(select(Offer, Product).join(Product, Product.id == Offer.product_id)
                                     .where(Offer.id == rule.offer_id, Offer.user_id == rule.user_id))).first()
        if not pair or not pair[0].affiliate_url:
            raise HTTPException(422, "Oferta sem link afiliado disponível.")
        offer, product = pair
        require_valid_link(offer, product.marketplace)
        link = offer.affiliate_url
    else:
        link = rule.link_url
        require_valid_link(SimpleNamespace(affiliate_url=link, affiliate_generated_at=rule.affiliate_generated_at),
                           rule.marketplace)
    if not link or not link.startswith("https://"):
        raise HTTPException(422, "Configure um link HTTPS para o produto.")
    text = rule.message_template.replace("{link}", link)
    if not 1 <= len(text) <= 1000:
        raise HTTPException(422, "A mensagem com o link deve ter até 1.000 caracteres.")
    return text


async def receive_comments(session, payload):
    if payload.get("object") != "instagram":
        return 0
    count = 0
    for entry in payload.get("entry", []):
        if not isinstance(entry, dict):
            continue
        account = await session.scalar(select(InstagramAccount).where(
            InstagramAccount.ig_id == str(entry.get("id", "")), InstagramAccount.status == "connected"))
        if not account:
            continue
        account.last_webhook_at = datetime.now(UTC)
        rules = (await session.scalars(select(InstagramRule).where(
            InstagramRule.account_id == account.id, InstagramRule.active.is_(True),
            InstagramRule.deleted.is_(False),
        ).order_by(InstagramRule.created_at, InstagramRule.id))).all()
        changes = entry.get("changes") or []
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict) or change.get("field") != "comments":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            comment_id, text = str(value.get("id", "")), value.get("text", "")
            media = value.get("media") or {}
            sender = value.get("from") or {}
            if not isinstance(media, dict) or not isinstance(sender, dict) or not isinstance(text, str):
                continue
            media_id, sender_id = str(media.get("id", "")), str(sender.get("id", ""))
            if not all(re.fullmatch(r"\d{1,100}", v) for v in (comment_id, media_id, sender_id)):
                continue
            if sender_id == account.ig_id:
                continue
            rule = next((r for r in rules if r.media_id == media_id and matches(text, r.keywords, r.match_mode)), None)
            # Unmatched comments are not retained; the outbox only stores requested replies.
            if not rule:
                continue
            identity = await session.scalar(insert(InstagramReply).values(
                user_id=account.user_id, account_id=account.id, rule_id=rule.id,
                comment_id=comment_id, media_id=media_id, comment_text=text[:10000],
                commenter_id=sender_id, status="pending", available_at=datetime.now(UTC),
            ).on_conflict_do_nothing(index_elements=["account_id", "comment_id"]).returning(InstagramReply.id))
            count += bool(identity)
    await session.commit()
    return count


async def process_replies(session, client=None):
    client = client or InstagramClient()
    now = datetime.now(UTC)
    # A crashed worker may have sent its request. Never automatically repeat it.
    await session.execute(update(InstagramReply).where(InstagramReply.status == "processing",
        InstagramReply.updated_at < now - timedelta(minutes=10)).values(
            status="unknown", error="Processamento interrompido; envio não confirmado. Confira o Instagram."))
    await session.commit()
    sent = 0
    deadline = time.monotonic() + 40
    for _ in range(15):
        if time.monotonic() >= deadline:
            break
        item = await session.scalar(select(InstagramReply).where(
            InstagramReply.status == "pending", InstagramReply.available_at <= datetime.now(UTC),
        ).order_by(InstagramReply.created_at).with_for_update(skip_locked=True).limit(1))
        if not item:
            break
        account = await session.get(InstagramAccount, item.account_id)
        rule = await session.get(InstagramRule, item.rule_id)
        if not account or account.status != "connected" or not rule or not rule.active or rule.deleted:
            item.status, item.error = "cancelled", "Conta desconectada ou regra pausada/removida."
            await session.commit()
            continue
        if aware(account.token_expires_at) <= datetime.now(UTC):
            item.status, item.error = "failed", "Conexão expirada. Reconecte o Instagram."
            await session.commit()
            continue
        # Serialize consumption before any HTTP request; subsequent runs cannot claim this item.
        item.status = "processing"
        item.attempts += 1
        await session.commit()
        sending = False
        try:
            comment = await client.comment(account, item.comment_id)
            created = datetime.fromisoformat(comment["timestamp"].replace("Z", "+00:00"))
            if created.tzinfo is None or not timedelta(0) <= datetime.now(UTC) - created < timedelta(days=7):
                raise HTTPException(422, "Comentário fora da janela de sete dias.")
            media = comment.get("media") or {}
            if str(media.get("id")) != rule.media_id or not matches(comment.get("text", ""), rule.keywords, rule.match_mode):
                raise HTTPException(422, "O comentário não corresponde mais ao post ou à palavra-chave.")
            # Recheck pauses and edits after the read-only request.
            await session.refresh(rule)
            await session.refresh(account)
            if not rule.active or rule.deleted or account.status != "connected":
                item.status, item.error = "cancelled", "Regra pausada ou conta desconectada."
                await session.commit()
                continue
            if item.media_id != rule.media_id or not matches(comment.get("text", ""), rule.keywords, rule.match_mode):
                raise HTTPException(422, "Regra alterada; comentário não corresponde mais.")
            item.message_text = await render_message(session, rule)
            await session.commit()
            sending = True
            item.message_id = await client.send(account, item.comment_id, item.message_text)
            item.status, item.sent_at, item.error = "sent", datetime.now(UTC), None
            sent += 1
        except InstagramError as exc:
            item.error = str(exc)
            if exc.unknown:
                item.status = "unknown"
            elif exc.retryable and item.attempts < 5:
                item.status, item.available_at = "pending", datetime.now(UTC) + timedelta(minutes=5)
            else:
                item.status = "failed"
        except HTTPException as exc:
            item.status, item.error = "failed", str(exc.detail)
        except Exception:
            item.status = "unknown" if sending else "failed"
            item.error = "Não foi possível confirmar o envio." if sending else "Não foi possível validar o comentário ou a conexão."
        await session.commit()
    return sent


async def refresh_accounts(session, client=None):
    client = client or InstagramClient()
    now = datetime.now(UTC)
    accounts = (await session.scalars(select(InstagramAccount).where(
        InstagramAccount.status == "connected",
        InstagramAccount.token_expires_at <= now + timedelta(days=10),
        InstagramAccount.token_refreshed_at <= now - timedelta(days=1),
    ).with_for_update(skip_locked=True))).all()
    for account in accounts:
        if aware(account.token_expires_at) <= now:
            account.status, account.error = "expired", "Token expirado. Reconecte sua conta."
            continue
        try:
            result = await client.request("GET", "https://graph.instagram.com/refresh_access_token",
                params={"grant_type": "ig_refresh_token", "access_token": decrypt_token(account.token_encrypted)})
            account.token_encrypted = encrypt_token(result["access_token"])
            account.token_expires_at = now + timedelta(seconds=int(result["expires_in"]))
            account.token_refreshed_at, account.error = now, None
        except Exception:
            account.error = "Falha ao renovar conexão. Tentaremos novamente; reconecte se persistir."
    await session.execute(delete(InstagramOAuthState).where(InstagramOAuthState.expires_at < now))
    await session.commit()
