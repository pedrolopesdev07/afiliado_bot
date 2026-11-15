import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1 import whatsapp
from app.db.base import (
    AutomationSettings,
    Base,
    Offer,
    Product,
    User,
    WhatsAppAccount,
    WhatsAppDestination,
    WhatsAppPublication,
)
from app.services.whatsapp import account_stats, eligibility, process_queue


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kw):
    return "JSON"


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as s:
            self.user = User(email="owner@test.local", password_hash="private-hash")
            self.other = User(email="other@test.local", password_hash="other-hash")
            s.add_all([self.user, self.other])
            await s.flush()
            product = Product(marketplace="shopee", external_id="test", title="Fone Bluetooth", image_url="https://example.test/a.jpg",
                              product_url="https://example.test/product", price=100)
            s.add(product)
            await s.flush()
            self.offer = Offer(user_id=self.user.id, product_id=product.id, price_snapshot=100,
                               affiliate_url="https://example.test/aff", generated_text="Oferta de teste com dados reais e link https://example.test/aff")
            self.account = WhatsAppAccount(user_id=self.user.id, nickname="Principal", status="connected", enabled=True, start_hour=0, end_hour=0)
            s.add_all([self.offer, self.account])
            await s.flush()
            self.dest = WhatsAppDestination(user_id=self.user.id, account_id=self.account.id, group_id="12345@g.us", name="Grupo teste")
            s.add(self.dest)
            await s.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()

    def plan(self):
        return whatsapp.PlanIn(offer_id=self.offer.id, group_ids=[self.dest.group_id], request_key=uuid4(), text=self.offer.generated_text)

    async def test_welcome_groups_require_token_selection_active_destination_and_enabled_account(self):
        from types import SimpleNamespace
        with patch.object(whatsapp, "get_settings", return_value=SimpleNamespace(whatsapp_bridge_token="private")):
            async with self.sessions() as s:
                with self.assertRaises(HTTPException) as denied:
                    await whatsapp.welcome_groups(self.account.id, "Bearer invalid", s)
                self.assertEqual(denied.exception.status_code, 401)
                dest = await s.get(WhatsAppDestination, self.dest.id)
                dest.selected = True
                await s.commit()
                self.assertEqual(await whatsapp.welcome_groups(self.account.id, "Bearer private", s),
                                 {"group_ids": [self.dest.group_id]})
                self.assertEqual(await whatsapp.welcome_groups(uuid4(), "Bearer private", s), {"group_ids": []})
                dest.selected = False
                await s.commit()
                self.assertEqual(await whatsapp.welcome_groups(self.account.id, "Bearer private", s), {"group_ids": []})
                dest.selected, dest.active = True, False
                await s.commit()
                self.assertEqual(await whatsapp.welcome_groups(self.account.id, "Bearer private", s), {"group_ids": []})
                dest.active = True
                account = await s.get(WhatsAppAccount, self.account.id)
                account.enabled = False
                await s.commit()
                self.assertEqual(await whatsapp.welcome_groups(self.account.id, "Bearer private", s), {"group_ids": []})

    async def test_join_sends_one_offer_in_matching_group_once(self):
        from app.services.whatsapp import send_join_offer
        async with self.sessions() as s:
            data = self.plan().model_copy(update={"scheduled_for": datetime.now(UTC) + timedelta(days=1)})
            ids = await whatsapp.enqueue(data, self.user, s)
            event_id = str(uuid4())
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                bridge.side_effect = [{"status": "connected"}, {"status": "sent", "message_id": "join-message"}]
                self.assertEqual((await send_join_offer(s, self.account.id, "999@g.us", str(uuid4())))["status"], "empty")
                self.assertEqual((await send_join_offer(s, self.account.id, self.dest.group_id, event_id))["status"], "sent")
                self.assertEqual((await send_join_offer(s, self.account.id, self.dest.group_id, event_id))["status"], "duplicate")
                self.assertEqual(bridge.await_count, 2)
            row = await s.get(WhatsAppPublication, ids["ids"][0])
            self.assertEqual(row.status, "sent")

    async def test_join_callback_requires_bridge_token(self):
        from types import SimpleNamespace
        data = whatsapp.MemberJoinedIn(account_id=self.account.id, group_id=self.dest.group_id, event_id=uuid4())
        with patch.object(whatsapp, "get_settings", return_value=SimpleNamespace(whatsapp_bridge_token="private")):
            async with self.sessions() as s:
                with self.assertRaises(HTTPException) as denied:
                    await whatsapp.member_joined(data, "Bearer invalid", s)
                self.assertEqual(denied.exception.status_code, 401)

    async def test_send_now_bypasses_schedule_and_pause_but_never_repeats(self):
        async with self.sessions() as s:
            data = self.plan().model_copy(update={"scheduled_for": datetime.now(UTC) + timedelta(days=2)})
            result = await whatsapp.enqueue(data, self.user, s)
            identity = result["ids"][0]
            account = await s.get(WhatsAppAccount, self.account.id)
            account.enabled = False
            await s.commit()
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                bridge.side_effect = [{"status": "connected"}, {"status": "sent", "message_id": "test-id"}]
                with self.assertRaises(HTTPException):
                    await whatsapp.action(identity, whatsapp.ActionIn(action="send"), self.other, s)
                result = await whatsapp.action(identity, whatsapp.ActionIn(action="send"), self.user, s)
                self.assertEqual(result["status"], "sent")
                with self.assertRaises(HTTPException):
                    await whatsapp.action(identity, whatsapp.ActionIn(action="send"), self.user, s)
                self.assertEqual(bridge.await_count, 2)
                self.assertEqual(bridge.call_args.args[2]["image_url"], "https://example.test/a.jpg")

    async def test_preview_does_not_send_and_enqueue_is_idempotent(self):
        async with self.sessions() as s:
            data = self.plan()
            result = await whatsapp.preview(data, self.user, s)
            self.assertEqual(result["plan"][0]["account_id"], self.account.id)
            self.assertEqual(await s.scalar(select(func.count(WhatsAppPublication.id))), 0)
            one = await whatsapp.enqueue(data, self.user, s)
            two = await whatsapp.enqueue(data, self.user, s)
            self.assertEqual(one, two)
            with self.assertRaises(HTTPException) as conflict:
                await whatsapp.enqueue(self.plan(), self.user, s)
            self.assertEqual(conflict.exception.status_code, 409)

    async def test_isolation_and_only_membership_accounts_can_be_selected(self):
        async with self.sessions() as s:
            with self.assertRaises(HTTPException) as denied:
                await whatsapp.preview(self.plan(), self.other, s)
            self.assertEqual(denied.exception.status_code, 404)
            with self.assertRaises(HTTPException):
                await whatsapp.connection(self.account.id, self.other, s)
            data = self.plan().model_copy(update={"group_ids": ["99999@g.us"]})
            result = await whatsapp.preview(data, self.user, s)
            self.assertTrue(result["plan"][0]["blocked"])

    async def test_group_lookup_failure_defers_without_blocking_account(self):
        async with self.sessions() as s:
            ids = await whatsapp.enqueue(self.plan(), self.user, s)
            async def external(method, path, data=None):
                return {"status": "connected" if method == "GET" else "deferred"}
            with patch("app.services.whatsapp.bridge", side_effect=external):
                self.assertEqual(await process_queue(s), 1)
                self.assertEqual(await process_queue(s), 0)
            row = await s.get(WhatsAppPublication, ids["ids"][0])
            self.assertEqual(row.status, "pending")
            self.assertIsNone(row.started_at)
            self.assertIsNone(row.sent_at)
            self.assertIn("2 minutos", row.error)

    async def test_unknown_delivery_blocks_retries_and_next_item(self):
        async with self.sessions() as s:
            ids = await whatsapp.enqueue(self.plan(), self.user, s)
            async def external(method, path, data=None):
                if method == "GET":
                    return {"status": "connected"}
                # Observe the durable claim through a separate DB session before external delivery.
                async with self.sessions() as verify:
                    claim = await verify.get(WhatsAppPublication, ids["ids"][0])
                    self.assertEqual(claim.status, "processing")
                raise HTTPException(503, "Timeout")
            with patch("app.services.whatsapp.bridge", side_effect=external) as call:
                self.assertEqual(await process_queue(s), 1)
                self.assertEqual(await process_queue(s), 0)
                self.assertEqual(call.await_count, 2)
            row = await s.get(WhatsAppPublication, ids["ids"][0])
            self.assertEqual(row.status, "processing")
            with self.assertRaises(HTTPException):
                await whatsapp.action(row.id, whatsapp.ActionIn(action="confirmed_absent"), self.user, s)
            row.started_at = datetime.now(UTC) - timedelta(minutes=6)
            await s.commit()
            await whatsapp.action(row.id, whatsapp.ActionIn(action="confirmed_absent"), self.user, s)
            self.assertEqual(row.status, "failed")
            await whatsapp.action(row.id, whatsapp.ActionIn(action="retry"), self.user, s)
            self.assertEqual(row.status, "retried")
            self.assertEqual(await s.scalar(select(func.count(WhatsAppPublication.id)).where(WhatsAppPublication.status == "pending")), 1)

    async def test_stale_unknown_attempt_does_not_block_next_offer(self):
        async with self.sessions() as s:
            ids = await whatsapp.enqueue(self.plan(), self.user, s)
            stale = await s.get(WhatsAppPublication, ids["ids"][0])
            stale.status = "processing"
            stale.started_at = datetime.now(UTC) - timedelta(minutes=6)
            s.add(WhatsAppPublication(user_id=self.user.id, offer_id=self.offer.id,
                account_id=self.account.id, destination_id=self.dest.id,
                text="Next", group_id=self.dest.group_id, request_key=str(uuid4()),
                status="pending", scheduled_for=datetime.now(UTC)))
            await s.commit()
            async def external(method, path, data=None):
                if method == "GET":
                    return {"status": "connected"}
                self.assertNotEqual(data["id"], str(stale.id))
                return {"status": "sent", "message_id": "next-message"}
            with patch("app.services.whatsapp.automation_delay", return_value=("ready", None)), patch("app.services.whatsapp.bridge", side_effect=external):
                self.assertEqual(await process_queue(s), 1)
                self.assertEqual(await process_queue(s), 0)
            await s.refresh(stale)
            self.assertEqual(stale.status, "processing")

    async def test_selected_queue_order_determines_next_whatsapp_send(self):
        async with self.sessions() as s:
            settings = AutomationSettings(
                user_id=self.user.id,
                enabled=True,
                publication_policy={"queue_order": "price_asc"},
            )
            products = [
                Product(
                    marketplace="shopee",
                    external_id="expensive",
                    title="Produto caro",
                    image_url="https://example.test/a.jpg",
                    product_url="https://example.test/expensive",
                    price=100,
                ),
                Product(
                    marketplace="shopee",
                    external_id="cheap",
                    title="Produto barato",
                    image_url="https://example.test/a.jpg",
                    product_url="https://example.test/cheap",
                    price=10,
                ),
            ]
            s.add_all([settings, *products])
            await s.flush()
            offers = [
                Offer(
                    user_id=self.user.id,
                    product_id=products[0].id,
                    price_snapshot=100,
                    affiliate_url="https://example.test/expensive-link",
                    generated_text="Oferta cara",
                ),
                Offer(
                    user_id=self.user.id,
                    product_id=products[1].id,
                    price_snapshot=10,
                    affiliate_url="https://example.test/cheap-link",
                    generated_text="Oferta barata",
                ),
            ]
            s.add_all(offers)
            await s.flush()
            s.add_all([
                WhatsAppPublication(
                    user_id=self.user.id,
                    account_id=self.account.id,
                    destination_id=self.dest.id,
                    offer_id=offer.id,
                    group_id=self.dest.group_id,
                    request_key=str(uuid4()),
                    text=offer.generated_text,
                    scheduled_for=datetime.now(UTC),
                )
                for offer in offers
            ])
            await s.commit()
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                bridge.side_effect = [
                    {"status": "connected"},
                    {"status": "sent", "message_id": "cheap"},
                ]
                self.assertEqual(await process_queue(s), 1)
            self.assertEqual(bridge.call_args_list[1].args[2]["text"], "Oferta barata")

    async def test_legacy_account_limits_do_not_block_publication(self):
        async with self.sessions() as s:
            a = await s.get(WhatsAppAccount, self.account.id)
            now = datetime.now(UTC)
            p = WhatsAppPublication(user_id=self.user.id, account_id=a.id, destination_id=self.dest.id, offer_id=self.offer.id,
                group_id=self.dest.group_id, request_key=str(uuid4()), text=self.offer.generated_text, status="sent",
                created_at=now - timedelta(days=15), started_at=now - timedelta(seconds=15), sent_at=now, scheduled_for=now)
            s.add(p)
            await s.commit()
            stats = await account_stats(s, a)
            self.assertEqual(stats["attempts_24h"], 1)
            a.daily_limit = 1
            a.hourly_limit = 1
            a.min_interval_seconds = 86400
            a.start_hour = (now.astimezone(ZoneInfo("America/Sao_Paulo")).hour + 1) % 24
            a.end_hour = (a.start_hour + 1) % 24
            self.assertIsNone(eligibility(a, stats))
            a.restricted_until = now + timedelta(hours=4)
            stats = await account_stats(s, a)
            self.assertIsNone(eligibility(a, stats))
            with patch("app.services.whatsapp.bridge", new_callable=AsyncMock) as bridge:
                bridge.return_value = {"status": "connected"}
                await process_queue(s)
                self.assertTrue(all(call.args[0] == "GET" for call in bridge.call_args_list))
