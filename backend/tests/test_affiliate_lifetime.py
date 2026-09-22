import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import test_whatsapp as fixtures
from fastapi import HTTPException

from app.api.v1 import offer_workflow, whatsapp
from app.db.base import (
    Offer,
    ProductCandidate,
    PublicationQueue,
    TelegramBot,
    TelegramDestination,
    WhatsAppPublication,
)
from app.services.affiliate_lifetime import expired_offer_count, lifetime
from app.services.automation import process_publication_queue, promote_candidate
from app.services.whatsapp import automation_delay, deliver


@pytest.mark.parametrize("marketplace,hours", [("mercado_livre", 24), ("shopee", 168)])
def test_expiration_boundary_is_based_on_generation(marketplace, hours):
    generated = datetime(2026, 9, 1, 12, tzinfo=UTC)
    offer = SimpleNamespace(affiliate_url="https://example.test/link", affiliate_generated_at=generated,
                            created_at=generated + timedelta(hours=20))
    deadline = generated + timedelta(hours=hours)
    assert not lifetime(offer, marketplace, deadline - timedelta(microseconds=1))["affiliate_expired"]
    assert lifetime(offer, marketplace, deadline)["affiliate_expired"]
    assert lifetime(offer, marketplace, deadline)["affiliate_expires_at"] == deadline
    assert not lifetime(offer, marketplace, deadline)["affiliate_date_estimated"]


def test_legacy_dates_are_estimated_and_other_stores_have_no_invented_deadline():
    offer = SimpleNamespace(affiliate_url="https://example.test/link", created_at=datetime(2020, 1, 1))
    assert lifetime(offer, "shopee")["affiliate_expired"]
    assert lifetime(offer, "shopee")["affiliate_date_estimated"]
    assert lifetime(offer, "aliexpress")["affiliate_expires_at"] is None


class AffiliateWorkflowTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.WorkflowTests.asyncSetUp
    asyncTearDown = fixtures.WorkflowTests.asyncTearDown
    plan = fixtures.WorkflowTests.plan

    async def test_clear_expired_is_scoped_and_preserves_active_deliveries(self):
        async with self.sessions() as session:
            result = await whatsapp.enqueue(self.plan(), self.user, session)
            row = await session.get(WhatsAppPublication, result["ids"][0])
            assert await offer_workflow.clear_expired_queue(self.user, session) == {"cleared": 0}
            offer = await session.get(Offer, self.offer.id)
            offer.affiliate_generated_at = datetime.now(UTC) - timedelta(days=8)
            await session.commit()
            assert await offer_workflow.clear_expired_queue(self.other, session) == {"cleared": 0}
            for status in ("processing", "sent"):
                row.status = status
                await session.commit()
                assert await offer_workflow.clear_expired_queue(self.user, session) == {"cleared": 0}
                assert row.status == status
            row.status = "failed"
            await session.commit()
            assert await offer_workflow.clear_expired_queue(self.user, session) == {"cleared": 1}
            await session.refresh(row)
            assert row.status == "cancelled"
            assert await expired_offer_count(session, self.user.id) == 0
            assert await offer_workflow.clear_expired_queue(self.user, session) == {"cleared": 0}

    async def test_forced_telegram_send_cannot_bypass_expiration(self):
        async with self.sessions() as session:
            offer = await session.get(Offer, self.offer.id)
            offer.affiliate_generated_at = datetime.now(UTC) - timedelta(days=8)
            bot = TelegramBot(user_id=self.user.id, name="Test", telegram_id="test-expired", token_encrypted="unused")
            session.add(bot)
            await session.flush()
            destination = TelegramDestination(user_id=self.user.id, bot_id=bot.id, name="Group",
                chat_id="test", destination_type="group", bot_can_post=True)
            session.add(destination)
            await session.flush()
            row = PublicationQueue(user_id=self.user.id, offer_id=offer.id, bot_id=bot.id,
                destination_id=destination.id, available_at=datetime.now(UTC))
            session.add(row)
            await session.commit()
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send:
                assert await process_publication_queue(session, user_id=self.user.id, force=True) == 0
                send.assert_not_awaited()
            assert row.status == "pending"
            assert "expirado" in row.last_error

    async def test_expired_whatsapp_is_blocked_and_renewal_updates_pending_text(self):
        async with self.sessions() as session:
            result = await whatsapp.enqueue(self.plan(), self.user, session)
            row = await session.get(WhatsAppPublication, result["ids"][0])
            offer = await session.get(Offer, self.offer.id)
            offer.affiliate_generated_at = datetime.now(UTC) - timedelta(days=8)
            await session.commit()
            assert (await automation_delay(session, self.account, row))[0] == "affiliate_expired"
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                with self.assertRaises(HTTPException):
                    await deliver(session, self.account, row)
                bridge.assert_not_awaited()
            assert row.status == "pending"
            assert await expired_offer_count(session, self.user.id) == 1
            assert await expired_offer_count(session, self.other.id) == 0
            queue = await offer_workflow.publication_queue(self.user, session)
            assert queue[0]["affiliate_expired"]
            assert queue[0]["delay_reason"] == "affiliate_expired"
            new_link = "https://example.test/new-affiliate"
            new_text = f"Oferta atualizada com link novo: {new_link}"
            await offer_workflow.update_affiliate_link(offer.id, offer_workflow.AffiliateLinkEdit(
                affiliate_url=new_link, affiliate_generated_at=datetime.now(UTC), message_text=new_text), self.user, session)
            assert row.text == new_text
            assert await expired_offer_count(session, self.user.id) == 0

    async def test_approval_does_not_reset_old_link_age(self):
        async with self.sessions() as session:
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=True), self.user, session)
            old = datetime.now(UTC) - timedelta(days=9)
            candidate = ProductCandidate(user_id=self.user.id, marketplace="shopee", external_id="older",
                title="Produto antigo", product_url="https://example.test/product", image_url="https://example.test/a.jpg",
                current_price=100, affiliate_url=self.offer.affiliate_url, message_text=self.offer.generated_text,
                created_at=old)
            session.add(candidate)
            await session.flush()
            offer = await promote_candidate(session, candidate, destination_ids=[self.dest.id])
            await session.commit()
            info = lifetime(offer, "shopee")
            assert info["affiliate_expired"]
            assert info["affiliate_date_estimated"]
            assert info["affiliate_generated_at"] == old

    async def test_count_is_distinct_and_link_edit_is_scoped(self):
        async with self.sessions() as session:
            result = await whatsapp.enqueue(self.plan(), self.user, session)
            row = await session.get(WhatsAppPublication, result["ids"][0])
            offer = await session.get(Offer, self.offer.id)
            offer.affiliate_generated_at = datetime.now(UTC) - timedelta(days=8)
            session.add(WhatsAppPublication(user_id=self.user.id, account_id=row.account_id,
                destination_id=row.destination_id, offer_id=offer.id, group_id="another@g.us",
                request_key=str(uuid4()), text=row.text, scheduled_for=datetime.now(UTC)))
            await session.commit()
            assert await expired_offer_count(session, self.user.id) == 1
            data = offer_workflow.AffiliateLinkEdit(affiliate_url=offer.affiliate_url,
                affiliate_generated_at=datetime.now(UTC), message_text=offer.generated_text)
            with self.assertRaises(HTTPException) as denied:
                await offer_workflow.update_affiliate_link(offer.id, data, self.other, session)
            assert denied.exception.status_code == 404
            row.status = "processing"
            await session.commit()
            with self.assertRaises(HTTPException) as busy:
                await offer_workflow.update_affiliate_link(offer.id, data, self.user, session)
            assert busy.exception.status_code == 409


def test_assistant_routes_are_removed():
    from fastapi import FastAPI

    from app.api.v1.router import router
    app = FastAPI()
    app.include_router(router)
    assert not any("intelligence" in path or path.startswith("/chat") or "suggest" in path
                   for path in app.openapi()["paths"])
