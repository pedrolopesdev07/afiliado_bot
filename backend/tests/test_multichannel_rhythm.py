from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import test_whatsapp as fixtures
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1 import offer_workflow, whatsapp
from app.db.base import (
    AutomationSettings,
    ProductCandidate,
    PublicationQueue,
    TelegramBot,
    TelegramDestination,
    WhatsAppPublication,
)
from app.services.automation import promote_candidate
from app.services.automation_destinations import selected_destinations
from app.services.publication_planning import (
    PublicationPlan,
    PublicationPolicy,
    plan_candidate_queue,
    random_slot,
)
from app.services.whatsapp import automation_delay, deliver


def test_slots_are_stable_and_respect_window():
    now = datetime(2026, 9, 21, 10, tzinfo=UTC)
    settings = SimpleNamespace(run_all_day=False, allowed_start_minute=600, allowed_end_minute=660)
    policy = PublicationPolicy(random_mode="day", random_posts=5)
    slot = random_slot(policy, "group", now, created=now, settings=settings)
    assert slot == random_slot(policy, "group", now + timedelta(seconds=20), created=now, settings=settings)
    assert slot.hour == 10  # Brasilia timezone on the returned value.
    next_slot = random_slot(policy, "group", now, last=slot, created=now, settings=settings)
    assert next_slot > slot


def test_typing_validation():
    with pytest.raises(ValueError):
        PublicationPolicy(typing_min_seconds=10, typing_max_seconds=2)
    with pytest.raises(ValueError):
        PublicationPolicy(typing_max_seconds=26)


class MultichannelTests(fixtures.WorkflowTests):
    async def test_move_pending_telegram_to_whatsapp(self):
        async with self.sessions() as session:
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=True), self.user, session)
            bot = TelegramBot(user_id=self.user.id, name="Telegram", telegram_id="move", token_encrypted="unused")
            session.add(bot)
            await session.flush()
            dest = TelegramDestination(user_id=self.user.id, bot_id=bot.id, name="Group", chat_id="move", destination_type="group", bot_can_post=True)
            session.add(dest)
            await session.flush()
            future = datetime.now(UTC) + timedelta(days=1)
            row = PublicationQueue(user_id=self.user.id, offer_id=self.offer.id, bot_id=bot.id, destination_id=dest.id, available_at=future, scheduled_for=future)
            session.add(row)
            await session.commit()
            result = await offer_workflow.edit_queue(row.id, offer_workflow.QueueEdit(message_text=self.offer.generated_text, priority=40, destination_id=self.dest.id), self.user, session)
            assert result["channel"] == "whatsapp"
            assert row.status == "cancelled"
            moved = await session.scalar(select(WhatsAppPublication).where(WhatsAppPublication.offer_id == self.offer.id))
            assert moved.account_id == self.account.id
            assert moved.destination_id == self.dest.id
            assert moved.priority == 40
            assert moved.scheduled_for.replace(tzinfo=UTC) == future
            assert moved.text == self.offer.generated_text

    async def test_save_mixed_destinations_without_single_bot(self):
        async with self.sessions() as session:
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=True), self.user, session)
            bot = TelegramBot(user_id=self.user.id, name="Telegram", telegram_id="mixed", token_encrypted="unused")
            session.add(bot)
            await session.flush()
            dest = TelegramDestination(user_id=self.user.id, bot_id=bot.id, name="Group", chat_id="mixed", destination_type="group", bot_can_post=True)
            session.add(dest)
            await session.flush()
            policy = PublicationPolicy(destination_ids=[dest.id, self.dest.id])
            result = await offer_workflow.publication_settings(offer_workflow.PublicationSettingsIn(policy=policy), self.user, session)
            assert result["policy"]["bot_id"] is None
            assert set(result["policy"]["destination_ids"]) == {str(dest.id), str(self.dest.id)}
            with pytest.raises(HTTPException) as denied:
                await offer_workflow.publication_settings(offer_workflow.PublicationSettingsIn(policy=policy), self.other, session)
            assert denied.value.status_code == 422

    async def test_approval_routes_to_exact_number_and_preserves_schedule(self):
        async with self.sessions() as session:
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=True), self.user, session)
            policy = PublicationPolicy(bot_id=self.account.id, destination_ids=[self.dest.id], random_mode="hour")
            await offer_workflow.publication_settings(offer_workflow.PublicationSettingsIn(policy=policy), self.user, session)
            candidate = ProductCandidate(user_id=self.user.id, marketplace="shopee", external_id="test",
                title="Fone Bluetooth", product_url="https://example.test/product", image_url="https://example.test/a.jpg",
                current_price=100, affiliate_url=self.offer.affiliate_url, message_text=self.offer.generated_text)
            session.add(candidate)
            await session.flush()
            await promote_candidate(session, candidate, destination_ids=[self.dest.id])
            future = datetime.now(UTC) + timedelta(days=1)
            await plan_candidate_queue(session, candidate.id, PublicationPlan(mode="date", scheduled_for=future, priority=50))
            await session.commit()
            row = await session.scalar(select(WhatsAppPublication).where(WhatsAppPublication.candidate_id == candidate.id))
            assert row.account_id == self.account.id
            assert row.destination_id == self.dest.id
            assert row.priority == 50
            assert row.scheduled_for.replace(tzinfo=UTC) == future
            queue = await offer_workflow.publication_queue(self.user, session)
            assert queue[0]["channel"] == "whatsapp"
            assert queue[0]["bot_id"] == self.account.id

    async def test_only_selected_owned_groups_are_automation_destinations(self):
        async with self.sessions() as session:
            assert await selected_destinations(session, self.user.id, [self.dest.id]) == []
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=True), self.user, session)
            rows = await offer_workflow.automation_destinations(self.user, session)
            assert [row["id"] for row in rows] == [self.dest.id]
            assert await selected_destinations(session, self.other.id, [self.dest.id]) == []
            await whatsapp.select_destination(self.dest.id, whatsapp.SelectionIn(selected=False), self.user, session)
            assert await offer_workflow.automation_destinations(self.user, session) == []

    async def test_typing_delay_and_global_pause(self):
        async with self.sessions() as session:
            result = await whatsapp.enqueue(self.plan(), self.user, session)
            row = await session.get(WhatsAppPublication, result["ids"][0])
            settings = AutomationSettings(user_id=self.user.id, enabled=False,
                publication_policy={"typing_enabled": True, "typing_random": False,
                                    "typing_min_seconds": 3, "typing_max_seconds": 8})
            session.add(settings)
            await session.commit()
            reason, _ = await automation_delay(session, self.account, row)
            assert reason == "paused"
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                bridge.return_value = {"status": "sent", "message_id": "test"}
                await deliver(session, self.account, row)
                assert bridge.call_args.args[2]["typing_seconds"] == 3
            assert row.status == "sent"
