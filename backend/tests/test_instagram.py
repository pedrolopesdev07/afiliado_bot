import base64
import hashlib
import hmac
import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import test_whatsapp as fixtures
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.deps import current_user
from app.api.v1 import instagram as api
from app.core.config import Settings
from app.core.security import decrypt_token, encrypt_token
from app.db.base import InstagramAccount, InstagramOAuthState, InstagramReply, InstagramRule
from app.db.session import get_session
from app.services import instagram as service


@pytest.mark.parametrize("text,keywords,mode,expected", [
    ("Quéro!", ["quero"], "word", True), ("REQUERO", ["quero"], "word", False),
    ("eu quero sim", ["quero"], "exact", False), (" QUERO  ", ["quero"], "exact", True),
    ("Manda   o link!", ["manda o link"], "word", True), ("oi", [".*"], "word", False),
])
def test_keyword_matching(text, keywords, mode, expected):
    assert service.matches(text, keywords, mode) == expected


def test_signature_requires_exact_body_and_secret():
    body = b'{"object":"instagram"}'
    signature = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert service.verify_signature(body, signature, "secret")
    assert not service.verify_signature(body + b" ", signature, "secret")
    assert not service.verify_signature(body, signature, "")


class InstagramTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.WorkflowTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.WorkflowTests.asyncSetUp(self)
        self.settings = Settings(_env_file=None, instagram_app_id="123", instagram_app_secret="secret",
            instagram_public_url="https://app.test", instagram_webhook_verify_token="verify")
        for module in (api, service):
            patcher = patch.object(module, "get_settings", return_value=self.settings)
            patcher.start()
            self.addCleanup(patcher.stop)
        async with self.sessions() as session:
            self.ig = InstagramAccount(user_id=self.user.id, ig_id="100", oauth_user_id="101", username="teste",
                token_encrypted=encrypt_token("private-token"), token_expires_at=datetime.now(UTC) + timedelta(days=60),
                token_refreshed_at=datetime.now(UTC), status="connected")
            session.add(self.ig)
            await session.flush()
            self.rule = InstagramRule(user_id=self.user.id, account_id=self.ig.id, name="Teste", media_id="200",
                media_label="Reel", keywords=["quero"], match_mode="word", message_template="Seu produto: {link}",
                link_url="https://s.shopee.com.br/produto", marketplace="shopee",
                affiliate_generated_at=datetime.now(UTC), active=True)
            session.add(self.rule)
            await session.commit()
        self.app = FastAPI()
        self.app.include_router(api.router)
        self.app.dependency_overrides[current_user] = lambda: self.user
        async def db():
            async with self.sessions() as session:
                yield session
        self.app.dependency_overrides[get_session] = db

    def event(self, text="QUERO", comment_id="300", media_id="200", account="100"):
        return {"object": "instagram", "entry": [{"id": account, "changes": [{"field": "comments",
            "value": {"id": comment_id, "text": text, "from": {"id": "400", "username": "pessoa"},
                      "media": {"id": media_id, "media_product_type": "REELS"}}}]}]}

    def client(self, timestamp=None):
        client = AsyncMock(spec=service.InstagramClient)
        client.comment.return_value = {"id": "300", "text": "QUERO", "media": {"id": "200"},
            "timestamp": (timestamp or datetime.now(UTC)).isoformat()}
        client.send.return_value = "message-1"
        return client

    async def test_webhook_verification_signature_and_persistent_dedup(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="https://app.test") as client:
            r = await client.get("/instagram/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify", "hub.challenge": "42"})
            assert r.status_code == 200 and r.text == "42"
            assert (await client.get("/instagram/webhook")).status_code == 403
            body = json.dumps(self.event()).encode()
            assert (await client.post("/instagram/webhook", content=body)).status_code == 403
            signature = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
            for _ in range(2):
                assert (await client.post("/instagram/webhook", content=body,
                    headers={"X-Hub-Signature-256": signature})).status_code == 200
        async with self.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(InstagramReply)) == 1
            item = await session.scalar(select(InstagramReply))
            assert item.status == "pending" and item.message_id is None

    async def test_filters_and_paused_rules_do_not_queue(self):
        async with self.sessions() as session:
            for event in [self.event(text="REQUERO"), self.event(media_id="999"), self.event(account="999")]:
                assert await service.receive_comments(session, event) == 0
            rule = await session.get(InstagramRule, self.rule.id)
            rule.active = False
            await session.commit()
            assert await service.receive_comments(session, self.event()) == 0

    async def test_send_exact_link_once_and_preserve_generation(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            client = self.client()
            assert await service.process_replies(session, client) == 1
            assert await service.receive_comments(session, self.event()) == 0
            assert await service.process_replies(session, client) == 0
            client.send.assert_awaited_once()
            assert client.send.call_args.args[1:] == ("300", "Seu produto: https://s.shopee.com.br/produto")
            item = await session.scalar(select(InstagramReply))
            assert item.status == "sent" and item.message_id == "message-1"

    async def test_unknown_delivery_is_never_retried(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            client = self.client()
            client.send.side_effect = service.InstagramError("Resposta perdida", unknown=True)
            assert await service.process_replies(session, client) == 0
            assert await service.process_replies(session, client) == 0
            assert (await session.scalar(select(InstagramReply))).status == "unknown"
            client.send.assert_awaited_once()

    async def test_explicit_rate_limit_waits_without_immediate_retry(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            client = self.client()
            client.send.side_effect = service.InstagramError("Limite da Meta", retryable=True)
            assert await service.process_replies(session, client) == 0
            item = await session.scalar(select(InstagramReply))
            assert item.status == "pending" and item.attempts == 1
            assert await service.process_replies(session, client) == 0
            client.send.assert_awaited_once()

    async def test_interrupted_send_becomes_unknown_and_is_not_repeated(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            item = await session.scalar(select(InstagramReply))
            item.status = "processing"
            item.updated_at = datetime.now(UTC) - timedelta(minutes=11)
            await session.commit()
            client = self.client()
            assert await service.process_replies(session, client) == 0
            await session.refresh(item)
            assert item.status == "unknown"
            client.send.assert_not_awaited()

    async def test_multiple_rules_still_send_only_once_per_comment(self):
        async with self.sessions() as session:
            session.add(InstagramRule(user_id=self.user.id, account_id=self.ig.id, name="Segunda",
                media_id="200", media_label="Reel", keywords=["quero"], match_mode="word",
                message_template="Outro: {link}", link_url="https://example.test", marketplace="manual", active=True))
            await session.commit()
            assert await service.receive_comments(session, self.event()) == 1
            client = self.client()
            assert await service.process_replies(session, client) == 1
            client.send.assert_awaited_once()

    async def test_data_deletion_requires_signature_and_removes_local_data(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
        raw = json.dumps({"algorithm": "HMAC-SHA256", "user_id": "101"}).encode()
        encoded = base64.urlsafe_b64encode(raw).rstrip(b"=")
        signature = base64.urlsafe_b64encode(hmac.new(b"secret", encoded, hashlib.sha256).digest()).rstrip(b"=")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="https://app.test") as client:
            assert (await client.post("/instagram/data-deletion", data={"signed_request": "bad"})).status_code == 403
            result = await client.post("/instagram/data-deletion", data={"signed_request": (signature + b"." + encoded).decode()})
            assert result.status_code == 200 and result.json()["confirmation_code"]
        async with self.sessions() as session:
            for model in (InstagramAccount, InstagramReply, InstagramRule):
                assert await session.scalar(select(func.count()).select_from(model)) == 0

    async def test_expired_comment_is_blocked_using_creation_not_webhook_time(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            client = self.client(datetime.now(UTC) - timedelta(days=8))
            assert await service.process_replies(session, client) == 0
            client.send.assert_not_awaited()
            assert (await session.scalar(select(InstagramReply))).status == "failed"

    async def test_expired_affiliate_link_is_blocked(self):
        async with self.sessions() as session:
            rule = await session.get(InstagramRule, self.rule.id)
            rule.affiliate_generated_at = datetime.now(UTC) - timedelta(days=8)
            await session.commit()
            await service.receive_comments(session, self.event())
            client = self.client()
            assert await service.process_replies(session, client) == 0
            client.send.assert_not_awaited()
            assert "expirado" in (await session.scalar(select(InstagramReply))).error

    async def test_pause_after_lookup_cancels_send(self):
        async with self.sessions() as session:
            await service.receive_comments(session, self.event())
            client = self.client()
            comment = client.comment.return_value
            async def pause(*args):
                rule = await session.get(InstagramRule, self.rule.id)
                rule.active = False
                await session.commit()
                return comment
            client.comment.side_effect = pause
            assert await service.process_replies(session, client) == 0
            client.send.assert_not_awaited()
            assert (await session.scalar(select(InstagramReply))).status == "cancelled"

    async def test_rule_and_history_are_scoped_and_preview_never_sends(self):
        async with self.sessions() as session:
            assert await api.rules(self.other, session) == []
            assert await api.replies(None, self.other, session) == []
            with pytest.raises(Exception) as error:
                await api.toggle_rule(self.rule.id, api.ActiveIn(active=False), self.other, session)
            assert error.value.status_code == 404
            data = api.RuleIn(account_id=self.ig.id, name="Regra", media_id="200", keywords=["QUERO"],
                message_template="Produto: {link}", offer_id=self.offer.id)
            with patch.object(service.InstagramClient, "send", AsyncMock()) as send:
                result = await api.preview(api.PreviewIn(rule=data, comment="Quero!"), self.user, session)
                assert result["matches"] and self.offer.affiliate_url in result["message"]
                send.assert_not_awaited()
            assert await session.scalar(select(func.count()).select_from(InstagramReply)) == 0

    async def test_rule_validation_and_media_ownership(self):
        values = dict(account_id=self.ig.id, name="Regra", media_id="200", keywords=["quero"],
                      message_template="Produto: {link}", offer_id=self.offer.id)
        with pytest.raises(ValidationError):
            api.RuleIn(**{**values, "message_template": "Sem marcador"})
        with pytest.raises(ValidationError):
            api.RuleIn(**{**values, "keywords": [""]})
        async with self.sessions() as session:
            with patch.object(service.InstagramClient, "owned_media", AsyncMock(side_effect=service.InstagramError("Post de outra conta"))):
                with pytest.raises(Exception) as error:
                    await api.create_rule(api.RuleIn(**values), self.user, session)
                assert error.value.status_code == 422

    async def test_oauth_binding_token_encryption_and_replay_rejection(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="https://app.test") as client:
            result = await client.post("/instagram/connect")
            state = parse_qs(urlsplit(result.json()["url"]).query)["state"][0]
            # Test router omits /api/v1; set cookie at its test callback path.
            client.cookies.set(api.STATE_COOKIE, state, path="/instagram/oauth/callback")
            assert (await client.get("/instagram/oauth/callback", params={"state": "wrong", "code": "code"})).status_code == 400
            with patch.object(service.InstagramClient, "exchange", AsyncMock(return_value=("new-secret-token", 5184000, {"user_id": "100", "username": "teste"}, "101"))), patch.object(service.InstagramClient, "subscribe", AsyncMock()):
                result = await client.get("/instagram/oauth/callback", params={"state": state, "code": "code"})
                assert result.status_code == 303 and "connected" in result.headers["location"]
                assert (await client.get("/instagram/oauth/callback", params={"state": state, "code": "code"})).status_code == 400
            public = await client.get("/instagram/accounts")
            assert "new-secret-token" not in public.text and "token_encrypted" not in public.text
        async with self.sessions() as session:
            account = await session.get(InstagramAccount, self.ig.id)
            assert account.token_encrypted != "new-secret-token"
            assert decrypt_token(account.token_encrypted) == "new-secret-token"
            assert await session.scalar(select(func.count()).select_from(InstagramOAuthState)) == 0

    async def test_refresh_and_disconnect(self):
        async with self.sessions() as session:
            account = await session.get(InstagramAccount, self.ig.id)
            account.token_expires_at = datetime.now(UTC) + timedelta(days=5)
            account.token_refreshed_at = datetime.now(UTC) - timedelta(days=50)
            await session.commit()
            client = self.client()
            client.request.return_value = {"access_token": "renewed", "expires_in": 5184000}
            await service.refresh_accounts(session, client)
            assert decrypt_token(account.token_encrypted) == "renewed"
            await service.receive_comments(session, self.event())
            await api.disconnect(account.id, self.user, session)
            assert account.token_encrypted == "" and account.status == "disconnected"
            assert (await session.scalar(select(InstagramReply))).status == "cancelled"


async def test_send_request_uses_comment_id_and_timeout_is_unknown(monkeypatch):
    settings = Settings(_env_file=None, instagram_api_version="v26.0")
    monkeypatch.setattr(service, "get_settings", lambda: settings)
    def handler(request):
        assert request.url.path == "/v26.0/100/messages"
        assert json.loads(request.content) == {"recipient": {"comment_id": "300"}, "message": {"text": "Link"}}
        raise httpx.ReadTimeout("Do not expose secrets", request=request)
    original = httpx.AsyncClient
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    account = InstagramAccount(ig_id="100", token_encrypted=encrypt_token("token"))
    with pytest.raises(service.InstagramError) as error:
        await service.InstagramClient().send(account, "300", "Link")
    assert error.value.unknown and "secrets" not in str(error.value)
