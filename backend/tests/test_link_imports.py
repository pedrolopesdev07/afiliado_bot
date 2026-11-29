import asyncio
import os
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1.automation import approve_candidate, approve_candidates_bulk, run_enabled_rules
from app.api.v1.link_imports import (
    BatchIn,
    EnqueueIn,
    MessageIn,
    SettingsIn,
    cancel_item,
    create_batch,
    edit_message,
    enqueue,
    get_batch,
    import_item,
    save_settings,
)
from app.api.v1.offer_workflow import (
    PublicationSettingsIn,
    QueueAction,
    QueueEdit,
    QueueOrderIn,
    ReviewEdit,
    edit_queue,
    edit_review,
    offer_to_review,
    publication_queue,
    publication_queue_order,
    publication_settings,
    queue_action,
)
from app.db.base import (
    AutomationSettings,
    Base,
    CandidateStatus,
    CommissionRate,
    DestinationType,
    LinkImportItem,
    MiningRule,
    Offer,
    Product,
    ProductCandidate,
    Publication,
    PublicationQueue,
    PublicationStatus,
    QueueStatus,
    ScanRun,
    TelegramBot,
    TelegramDestination,
    User,
)
from app.schemas import CandidateApprove, CandidateBulkApprove, MiningRunIn
from app.services.automation import process_publication_queue, scan_due_rules, scan_rule
from app.services.marketplaces import MarketplaceError, NormalizedProduct
from app.services.product_import import ImportedProduct, ProductImportError
from app.services.publication_planning import PublicationPlan, PublicationPolicy
from app.services.telegram import TelegramDeliveryUnknown, TelegramError


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kwargs):
    return "JSON"


class LinkImportsTests(unittest.IsolatedAsyncioTestCase):
    database_url = "sqlite+aiosqlite:///:memory:"

    async def asyncSetUp(self):
        self.engine = create_async_engine(self.database_url)

        if self.engine.dialect.name == "sqlite":
            @event.listens_for(self.engine.sync_engine, "connect")
            def sqlite_lock(connection, _record):
                connection.create_function("pg_advisory_xact_lock", 1, lambda value: None)

        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as session:
            self.user = User(email="links@test.local", password_hash="test")
            self.other = User(email="other-links@test.local", password_hash="test")
            session.add_all([self.user, self.other])
            await session.flush()
            bot = TelegramBot(
                user_id=self.user.id, name="Test", telegram_id="123", token_encrypted="test"
            )
            session.add(bot)
            await session.flush()
            self.dest = TelegramDestination(
                user_id=self.user.id,
                bot_id=bot.id,
                name="Canal",
                chat_id="123",
                destination_type=DestinationType.channel,
                bot_can_post=True,
            )
            session.add_all(
                [
                    self.dest,
                    CommissionRate(
                        marketplace="mercado_livre",
                        affiliate_profile="generalist",
                        category_name="Eletrônicos, Áudio e Vídeo",
                        direct_rate=Decimal("5"),
                        indirect_rate=Decimal("2.5"),
                        coupon_rate=Decimal("3"),
                        effective_from=datetime.now(UTC) - timedelta(days=1),
                    ),
                    CommissionRate(
                        marketplace="mercado_livre",
                        affiliate_profile="generalist",
                        category_name="Mais Categorias",
                        direct_rate=Decimal("12"),
                        indirect_rate=Decimal("6"),
                        coupon_rate=Decimal("3"),
                        effective_from=datetime.now(UTC) - timedelta(days=1),
                    ),
                ]
            )
            await session.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def create(self, session, text="https://meli.la/test"):
        return await create_batch(
            BatchIn(id=uuid4(), name="Meu lote", text=text), self.user, session
        )

    async def imported(self, session):
        batch = await self.create(session)
        with patch(
            "app.api.v1.link_imports.importer.import_url", new_callable=AsyncMock
        ) as importer:
            importer.return_value = ImportedProduct(
                marketplace="mercado_livre",
                external_id="MLB123",
                title="Fone de ouvido",
                image_url="https://example.test/a.jpg",
                product_url="https://produto.mercadolivre.com.br/MLB-123",
                price=Decimal("99"),
            )
            result = await import_item(batch["id"], batch["items"][0]["id"], self.user, session)
            again = await import_item(batch["id"], batch["items"][0]["id"], self.user, session)
            self.assertEqual(importer.await_count, 1)
            self.assertEqual(result["items"][0]["offer_id"], again["items"][0]["offer_id"])
            return result

    async def test_import_preserves_affiliate_url_and_never_enqueues(self):
        async with self.sessions() as session:
            result = await self.imported(session)
            item = result["items"][0]
            self.assertIn("https://meli.la/test", item["message"])
            self.assertEqual(item["queue"], [])
            self.assertFalse(result["settings"]["enabled"])
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 1)

    async def planned_queue(self, session, marketplace="shopee", identity="planned", priority=0):
        product = Product(marketplace=marketplace, external_id=identity, title=identity,
                          product_url="https://example.test/product", image_url="https://example.test/a.jpg", price=Decimal("50"))
        session.add(product)
        await session.flush()
        offer = Offer(user_id=self.user.id, product_id=product.id, affiliate_url="https://example.test/link",
                      price_snapshot=Decimal("50"), generated_text=identity)
        session.add(offer)
        await session.flush()
        row = PublicationQueue(user_id=self.user.id, offer_id=offer.id, bot_id=self.dest.bot_id,
                               destination_id=self.dest.id, available_at=datetime.now(UTC), priority=priority)
        session.add(row)
        await session.commit()
        return row

    async def test_scheduled_approval_waits_and_retry_preserves_date(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            candidate = await offer_to_review(batch["items"][0]["offer_id"], self.user, session)
            target = datetime.now(UTC) + timedelta(days=2)
            await approve_candidate(candidate.id, CandidateApprove(destination_ids=[self.dest.id], send_now=False,
                plan=PublicationPlan(mode="date", scheduled_for=target, priority=100)), self.user, session)
            row = await session.scalar(select(PublicationQueue).where(PublicationQueue.candidate_id == candidate.id))
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send:
                self.assertEqual(await process_publication_queue(session, force=True, user_id=self.user.id), 0)
                send.assert_not_awaited()
            await queue_action(row.id, QueueAction(action="cancel"), self.user, session)
            await queue_action(row.id, QueueAction(action="retry"), self.user, session)
            self.assertEqual(row.available_at.replace(tzinfo=UTC), target)

    async def test_marketplace_preference_and_urgent_priority_determine_actual_send(self):
        async with self.sessions() as session:
            await publication_settings(PublicationSettingsIn(enabled=True,
                policy=PublicationPolicy(preferred_marketplace="mercado_livre")), self.user, session)
            shopee = await self.planned_queue(session, identity="shopee-normal")
            ml = await self.planned_queue(session, "mercado_livre", "ml-normal")
            urgent = await self.planned_queue(session, identity="shopee-urgent", priority=100)
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock, return_value="42"), patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                self.assertEqual(await process_publication_queue(session, user_id=self.user.id, force=True, limit=1), 1)
                self.assertEqual(urgent.status, QueueStatus.completed)
                self.assertEqual(ml.status, QueueStatus.pending)
                self.assertEqual(await process_publication_queue(session, user_id=self.user.id, force=True, limit=1), 1)
                self.assertEqual(ml.status, QueueStatus.completed)
                self.assertEqual(shopee.status, QueueStatus.pending)

    async def test_selected_queue_order_determines_next_actual_send(self):
        async with self.sessions() as session:
            await publication_settings(PublicationSettingsIn(
                enabled=True, policy=PublicationPolicy(queue_order="price_asc")
            ), self.user, session)
            expensive = await self.planned_queue(session, identity="expensive")
            cheap = await self.planned_queue(session, identity="cheap")
            (await session.get(Offer, expensive.offer_id)).price_snapshot = Decimal("100")
            (await session.get(Offer, cheap.offer_id)).price_snapshot = Decimal("10")
            await session.commit()
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock, return_value="42"), patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                self.assertEqual(await process_publication_queue(
                    session, user_id=self.user.id, force=True, limit=1
                ), 1)
            self.assertEqual(cheap.status, QueueStatus.completed)
            self.assertEqual(expensive.status, QueueStatus.pending)

    async def test_weekdays_daily_limit_and_expiry_are_enforced(self):
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("America/Sao_Paulo")).weekday()
        async with self.sessions() as session:
            await publication_settings(PublicationSettingsIn(enabled=True, policy=PublicationPolicy(
                allowed_weekdays=[(today+1)%7], daily_limit=1)), self.user, session)
            first = await self.planned_queue(session, identity="first")
            second = await self.planned_queue(session, identity="second")
            expired = await self.planned_queue(session, identity="expired", priority=100)
            expired.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            # Different groups avoid the per-group interval masking the daily limit.
            other_dest = TelegramDestination(user_id=self.user.id, bot_id=self.dest.bot_id, name="Outro grupo",
                chat_id="987", destination_type=DestinationType.group, bot_can_post=True)
            session.add(other_dest)
            await session.flush()
            second.destination_id = other_dest.id
            await session.commit()
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock, return_value="42") as send, patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                self.assertEqual(await process_publication_queue(session, user_id=self.user.id), 0)
                send.assert_not_awaited()
                self.assertEqual(expired.status, QueueStatus.cancelled)
                await publication_settings(PublicationSettingsIn(enabled=True, policy=PublicationPolicy(daily_limit=1)), self.user, session)
                self.assertEqual(await process_publication_queue(session, user_id=self.user.id), 1)
                self.assertEqual(second.status, QueueStatus.pending)
                self.assertEqual(first.status, QueueStatus.completed)

    async def test_default_bot_rejects_foreign_or_mismatched_groups(self):
        async with self.sessions() as session:
            with self.assertRaises(HTTPException) as denied:
                await publication_settings(PublicationSettingsIn(policy=PublicationPolicy(
                    bot_id=self.dest.bot_id, destination_ids=[self.dest.id])), self.other, session)
            self.assertEqual(denied.exception.status_code, 422)
            with self.assertRaises(HTTPException):
                await publication_settings(PublicationSettingsIn(policy=PublicationPolicy(
                    bot_id=self.dest.bot_id, destination_ids=[uuid4()])), self.user, session)
            result = await publication_settings(PublicationSettingsIn(policy=PublicationPolicy(
                bot_id=self.dest.bot_id, destination_ids=[self.dest.id])), self.user, session)
            self.assertEqual(result["policy"]["destination_ids"], [str(self.dest.id)])

    async def test_shared_review_edits_enqueue_without_sending_and_manage_queue(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            offer_id = batch["items"][0]["offer_id"]
            with self.assertRaises(HTTPException) as denied:
                await offer_to_review(offer_id, self.other, session)
            self.assertEqual(denied.exception.status_code, 404)
            candidate = await offer_to_review(offer_id, self.user, session)
            self.assertEqual(candidate.status, CandidateStatus.pending_review)
            edit = ReviewEdit(title="Fone revisado", current_price="80.00",
                              affiliate_url="https://meli.la/test", message_text="Oferta revisada R$ 80")
            await edit_review(candidate.id, edit, self.user, session)
            again = await offer_to_review(offer_id, self.user, session)
            self.assertEqual(again.title, "Fone revisado")
            self.assertEqual(await session.scalar(select(func.count()).select_from(ProductCandidate)), 1)
            with patch("app.api.v1.automation.process_publication_queue", new_callable=AsyncMock) as send:
                await approve_candidate(candidate.id, CandidateApprove(
                    destination_ids=[self.dest.id], send_now=False), self.user, session)
                send.assert_not_awaited()
            rows = await publication_queue(self.user, session)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["message_text"], "Oferta revisada R$ 80")
            self.assertEqual(await publication_queue(self.other, session), [])
            identity = rows[0]["id"]
            with self.assertRaises(HTTPException):
                await queue_action(identity, QueueAction(action="cancel"), self.other, session)
            await edit_queue(identity, QueueEdit(message_text="Texto da fila", priority=10), self.user, session)
            await queue_action(identity, QueueAction(action="cancel"), self.user, session)
            self.assertEqual((await publication_queue(self.user, session))[0]["status"], QueueStatus.cancelled)
            await queue_action(identity, QueueAction(action="retry"), self.user, session)
            with patch("app.api.v1.offer_workflow.process_publication_queue", new_callable=AsyncMock, return_value=1) as send:
                await queue_action(identity, QueueAction(action="send"), self.user, session)
                self.assertEqual(send.call_args.kwargs["queue_ids"], [identity])
                self.assertEqual(send.call_args.kwargs["user_id"], self.user.id)

    async def test_changing_one_queue_destination_preserves_other_queues_and_defaults(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            other = TelegramDestination(user_id=self.user.id, bot_id=self.dest.bot_id,
                name="Outro grupo", chat_id="987654", destination_type=DestinationType.group,
                bot_can_post=True)
            settings = AutomationSettings(user_id=self.user.id,
                publication_policy={"destination_ids": [str(self.dest.id)]})
            session.add_all([other, settings])
            await session.flush()
            offer_id = batch["items"][0]["offer_id"]
            rows = [PublicationQueue(user_id=self.user.id, offer_id=offer_id,
                bot_id=self.dest.bot_id, destination_id=self.dest.id,
                available_at=datetime.now(UTC), status=QueueStatus.pending) for _ in range(2)]
            session.add_all(rows)
            await session.commit()
            await edit_queue(rows[0].id, QueueEdit(message_text="Texto da fila",
                destination_id=other.id), self.user, session)
            await session.refresh(rows[0])
            await session.refresh(rows[1])
            await session.refresh(settings)
            self.assertEqual(rows[0].destination_id, other.id)
            self.assertEqual(rows[1].destination_id, self.dest.id)
            self.assertEqual(settings.publication_policy["destination_ids"], [str(self.dest.id)])

    async def test_bulk_queue_does_not_send_and_settings_apply_to_legacy_batches(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            candidate = await offer_to_review(batch["items"][0]["offer_id"], self.user, session)
            with patch("app.api.v1.automation.process_publication_queue", new_callable=AsyncMock) as send:
                result = await approve_candidates_bulk(CandidateBulkApprove(
                    candidate_ids=[candidate.id], destination_ids=[self.dest.id], send_now=False), self.user, session)
                self.assertEqual(result, {"approved": 1, "sent": 0})
                send.assert_not_awaited()
            await publication_settings(SettingsIn(enabled=True, minimum_interval_minutes=20,
                                                  maximum_interval_minutes=30), self.user, session)
            updated = await get_batch(batch["id"], self.user, session)
            self.assertTrue(updated["settings"]["enabled"])
            self.assertEqual(updated["settings"]["minimum_interval_minutes"], 20)
            await publication_settings(SettingsIn(enabled=False), self.user, session)
            self.assertFalse((await get_batch(batch["id"], self.user, session))["settings"]["enabled"])

    async def test_queue_order_saves_in_existing_policy_without_resetting_schedule(self):
        async with self.sessions() as session:
            settings = AutomationSettings(
                user_id=self.user.id,
                scheduled_send_enabled=True,
                publication_policy={"typing_enabled": True},
            )
            session.add(settings)
            await session.commit()
            result = await publication_queue_order(
                QueueOrderIn(queue_order="price_desc"), self.user, session
            )
            self.assertEqual(result["policy"]["queue_order"], "price_desc")
            self.assertTrue(result["policy"]["typing_enabled"])
            self.assertTrue(settings.scheduled_send_enabled)
            shuffled = await publication_queue_order(
                QueueOrderIn(queue_order="random", reshuffle=True), self.user, session
            )
            seed = shuffled["policy"]["queue_random_seed"]
            self.assertTrue(seed)
            reshuffled = await publication_queue_order(
                QueueOrderIn(queue_order="random", reshuffle=True), self.user, session
            )
            self.assertNotEqual(seed, reshuffled["policy"]["queue_random_seed"])
            self.assertEqual(reshuffled["policy"]["queue_order"], "random")
            self.assertTrue(reshuffled["policy"]["typing_enabled"])
            self.assertTrue(settings.scheduled_send_enabled)

    async def test_miner_review_never_processes_other_queue_and_direct_is_scoped(self):
        from types import SimpleNamespace
        async with self.sessions() as session:
            batch = await self.imported(session)
            candidate = await offer_to_review(batch["items"][0]["offer_id"], self.user, session)
            run = SimpleNamespace(items_found=1, items_accepted=1,
                                  candidate_ids=[candidate.id], status=SimpleNamespace(value="completed"))
            with patch("app.api.v1.automation.scan_rule", new_callable=AsyncMock, return_value=run), patch(
                "app.api.v1.automation.process_publication_queue", new_callable=AsyncMock, return_value=1
            ) as send:
                result = await run_enabled_rules(MiningRunIn(delivery_mode="review"), self.user, session)
                self.assertEqual(result["sent"], 0)
                send.assert_not_awaited()
                result = await run_enabled_rules(MiningRunIn(delivery_mode="direct", destination_ids=[self.dest.id]), self.user, session)
                self.assertEqual(result["sent"], 1)
                self.assertEqual(send.call_args.kwargs["candidate_id"], candidate.id)
                self.assertEqual(send.call_args.kwargs["user_id"], self.user.id)

    async def test_recurring_routing_is_independent_from_publication_switch(self):
        from types import SimpleNamespace
        async with self.sessions() as session:
            settings = AutomationSettings(user_id=self.user.id, enabled=False, minimum_offer_score=0)
            rule = MiningRule(user_id=self.user.id, name="Recorrente", marketplace="shopee",
                              required_keywords=["fone"], destination_id=self.dest.id,
                              bot_id=self.dest.bot_id, destination_ids=[str(self.dest.id)],
                              minimum_discount=0, minimum_sales=0,
                              filters={"delivery_mode": "review", "mining_enabled": True})
            session.add_all([settings, rule])
            await session.commit()
            provider = SimpleNamespace(search_offers=AsyncMock(return_value=[NormalizedProduct(
                marketplace="shopee", external_id="shopee-1", title="Fone novo", sales_count=150,
                price=Decimal("80"), image_url="https://example.test/a.jpg",
                product_url="https://shopee.com.br/product/1/2", affiliate_url="https://s.shopee.com.br/test")]))
            with patch("app.services.automation.provider_for", return_value=provider):
                run = await scan_rule(session, rule)
                self.assertEqual(run.status.value, "completed", run.error_message)
                self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)
                rule.filters = {"delivery_mode": "direct", "mining_enabled": True}
                await session.commit()
                run = await scan_rule(session, rule)
                self.assertEqual(run.status.value, "completed", run.error_message)
                self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 1)
            rule.next_run_at = None
            await session.commit()
            with patch("app.services.automation.scan_rule", new_callable=AsyncMock, return_value=run) as scan, patch(
                "app.services.automation.process_publication_queue", new_callable=AsyncMock, return_value=0
            ):
                await scan_due_rules(session)
                scan.assert_awaited_once()
                rule.filters = {"delivery_mode": "review", "mining_enabled": False}
                settings.enabled = True
                await session.commit()
                scan.reset_mock()
                await scan_due_rules(session)
                scan.assert_not_awaited()

    async def test_shopee_random_search_mixes_terms_and_keeps_unmapped_categories(self):
        async with self.sessions() as session:
            rule = MiningRule(
                user_id=self.user.id,
                name="Busca variada",
                marketplace="shopee",
                enabled=True,
                categories=[],
                required_keywords=[],
                blocked_keywords=[],
                minimum_discount=0,
                minimum_sales=0,
                filters={"category_mode": "random"},
            )
            session.add(rule)
            await session.commit()
            searched = []

            async def search(filters, _access_token):
                keywords = filters["required_keywords"]
                keyword = keywords[0] if keywords else ""
                searched.append(keyword)
                if keyword == "busca ampla":
                    return [
                        NormalizedProduct(
                            marketplace="shopee",
                            external_id="categoria-1",
                            title="Oferta da categoria um",
                            image_url="https://example.test/image.jpg",
                            product_url="https://example.test/categoria-1",
                            price=Decimal("50"),
                            category_ids=["101", "999"],
                        ),
                        NormalizedProduct(
                            marketplace="shopee",
                            external_id="categoria-2",
                            title="Oferta da categoria dois",
                            image_url="https://example.test/image.jpg",
                            product_url="https://example.test/categoria-2",
                            price=Decimal("50"),
                            category_ids=["202", "999"],
                        ),
                    ]
                return [NormalizedProduct(
                    marketplace="shopee",
                    external_id=keyword,
                    title=f"Oferta {keyword}",
                    image_url="https://example.test/image.jpg",
                    product_url=f"https://example.test/{keyword.replace(' ', '-')}",
                    price=Decimal("50"),
                    category_ids=[str(len(searched)), "999"],
                )]

            with patch("app.services.automation.provider_for") as provider_for:
                provider_for.return_value.search_offers = AsyncMock(side_effect=search)
                run = await scan_rule(session, rule, limit=20, force_review=True)

            self.assertEqual(len(searched), 5)
            self.assertEqual(len(set(searched)), 5)
            self.assertEqual(run.items_found, 5)

            searched.clear()
            with patch("app.services.automation.provider_for") as provider_for:
                provider_for.return_value.search_offers = AsyncMock(side_effect=search)
                run = await scan_rule(
                    session,
                    rule,
                    limit=20,
                    force_review=True,
                    filters={
                        "search_mode": "filtered",
                        "search_keywords": [],
                        "required_keywords": [],
                        "minimum_discount": 0,
                        "minimum_sales": 0,
                        "sort_by": "relevance",
                    },
                )
            self.assertEqual(searched, [""])
            self.assertEqual(run.status.value, "completed", run.error_message)

            searched.clear()
            with patch("app.services.automation.provider_for") as provider_for:
                provider_for.return_value.search_offers = AsyncMock(side_effect=search)
                run = await scan_rule(
                    session,
                    rule,
                    limit=20,
                    force_review=True,
                    filters={
                        "search_mode": "filtered",
                        "search_keywords": ["busca ampla"],
                        "category_name": "Categoria sem ID",
                        "required_keywords": [],
                        "minimum_discount": 0,
                        "minimum_sales": 0,
                        "sort_by": "relevance",
                    },
                )
            self.assertEqual(searched, ["busca ampla"])
            self.assertEqual(run.items_found, 2)

    async def test_preferred_seller_search_failure_falls_back_to_normal_search(self):
        async with self.sessions() as session:
            rule = MiningRule(
                user_id=self.user.id,
                name="Busca qualificada",
                marketplace="shopee",
                categories=[],
                required_keywords=["fone"],
                blocked_keywords=[],
                minimum_discount=0,
                minimum_sales=0,
            )
            session.add(rule)
            await session.commit()
            product = NormalizedProduct(
                marketplace="shopee",
                external_id="shopee-fone-1",
                title="Fone bluetooth",
                image_url="https://example.test/fone.jpg",
                product_url="https://example.test/fone",
                price=Decimal("50"),
            )
            provider = type("Provider", (), {})()
            provider.search_offers = AsyncMock(
                side_effect=[MarketplaceError("System Error"), [product]]
            )

            with patch("app.services.automation.provider_for", return_value=provider):
                run = await scan_rule(
                    session,
                    rule,
                    force_review=True,
                    filters={
                        "search_mode": "filtered",
                        "required_keywords": ["fone"],
                        "search_keywords": ["fone"],
                        "prefer_key_sellers": True,
                        "sort_by": "featured",
                        "minimum_discount": 0,
                        "minimum_sales": 0,
                    },
                )

            self.assertEqual(run.status.value, "completed", run.error_message)
            self.assertEqual(run.items_found, 1)
            self.assertEqual(len(run.warnings), 1)
            self.assertIn("System Error", run.warnings[0])
            self.assertEqual(provider.search_offers.await_count, 2)

    async def test_pasted_shopee_link_generates_review_and_preserves_affiliate_url(self):
        from app.services.shopee_links import import_link
        async with self.sessions() as session:
            imported = ImportedProduct(marketplace="shopee", external_id="999",
                title="Fone Bluetooth", image_url="https://example.test/a.jpg",
                product_url="https://shopee.com.br/product/1/999", price=Decimal("50"))
            url = "https://s.shopee.com.br/example"
            generated = datetime.now(UTC) - timedelta(hours=1)
            with patch("app.services.shopee_links.ProductImporter.import_url", new_callable=AsyncMock, return_value=imported):
                result = await import_link(session, self.user.id, url, generated)
                repeated = await import_link(session, self.user.id, url, generated)
            self.assertEqual(result["id"], repeated["id"])
            candidate = await session.scalar(select(ProductCandidate).where(ProductCandidate.user_id == self.user.id))
            self.assertEqual(candidate.status, CandidateStatus.pending_review)
            self.assertEqual(candidate.affiliate_url, url)
            self.assertIn(url, candidate.message_text)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)
            candidate.status = CandidateStatus.queued
            await session.commit()
            with self.assertRaises(HTTPException) as denied:
                await import_link(session, self.user.id, url, generated)
            self.assertEqual(denied.exception.status_code, 409)

    async def test_pasted_shopee_links_reject_foreign_domains_before_fetch(self):
        from app.services.shopee_links import import_link
        async with self.sessions() as session:
            with patch("app.services.shopee_links.ProductImporter.import_url", new_callable=AsyncMock) as fetch:
                with self.assertRaises(HTTPException):
                    await import_link(session, self.user.id, "https://example.test/product", datetime.now(UTC))
                fetch.assert_not_awaited()

    async def test_shopee_accepts_supplement_with_100_sales_despite_old_acceptance_filters(self):
        async with self.sessions() as session:
            rule = MiningRule(user_id=self.user.id, name="Teste suplementos", marketplace="shopee",
                required_keywords=[], blocked_keywords=[], categories=[], minimum_discount=90,
                minimum_rating=Decimal("5"), minimum_sales=1000, minimum_price=Decimal("500"),
                maximum_price=Decimal("600"), filters={"delivery_mode": "review"})
            session.add(rule)
            await session.commit()
            provider = type("Provider", (), {"warnings": []})()
            provider.search_offers = AsyncMock(return_value=[NormalizedProduct(
                marketplace="shopee", external_id="whey-100", title="Whey chocolate 900g",
                image_url="https://example.test/a.jpg", product_url="https://example.test/p",
                price=Decimal("50"), sales_count=100, category_ids=["100629"],
            )])
            with patch("app.services.automation.provider_for", return_value=provider):
                run = await scan_rule(session, rule, force_review=True, filters={
                    "search_mode": "filtered", "minimum_commission_rate": 90,
                    "minimum_commission_value": 500, "store": "Outra loja",
                })
            self.assertEqual(run.status.value, "completed", run.error_message)
            self.assertEqual(run.items_accepted, 1)

    async def test_shopee_category_with_missing_database_id_uses_affiliate_id(self):
        from app.db.base import MarketplaceCategory
        async with self.sessions() as session:
            session.add(MarketplaceCategory(
                marketplace="shopee", slug="beleza", name="Beleza", external_id=None,
            ))
            await session.commit()
            provider = type("Provider", (), {"warnings": []})()
            provider.search_offers = AsyncMock(return_value=[NormalizedProduct(
                marketplace="shopee", external_id="beauty-1", title="Perfume Floral",
                image_url="https://example.test/a.jpg", product_url="https://example.test/p",
                price=Decimal("50"), sales_count=500, category_ids=["100630"],
            )])
            with patch("app.services.automation.provider_for", return_value=provider):
                result = await run_enabled_rules(MiningRunIn(
                    search_mode="filtered", marketplace="shopee", category="Beleza",
                    delivery_mode="review", limit=1,
                ), self.user, session)
            self.assertEqual(result["found"], 1)
            self.assertEqual(result["sent"], 0)
            self.assertEqual([product["product_url"] for product in result["products"]], ["https://example.test/p"])
            self.assertEqual(result["products"][0]["title"], "Perfume Floral")
            sent_filters = provider.search_offers.call_args.args[0]
            self.assertEqual(sent_filters["product_cat_id"], "100630")
            self.assertEqual(sent_filters["required_keywords"], [])
            self.assertEqual(sent_filters["page"], 1)

    async def test_shopee_search_failure_is_recorded_and_returns_gateway_error(self):
        async with self.sessions() as session:
            provider = type("Provider", (), {})()
            provider.search_offers = AsyncMock(
                side_effect=MarketplaceError("Shopee System Error")
            )

            with (
                patch("app.services.automation.provider_for", return_value=provider),
                self.assertRaises(HTTPException) as caught,
            ):
                await run_enabled_rules(
                    MiningRunIn(
                        search_mode="filtered",
                        marketplace="shopee",
                        product_type="fone",
                        sort_by="featured",
                        prefer_key_sellers=True,
                    ),
                    self.user,
                    session,
                )

            self.assertEqual(caught.exception.status_code, 502)
            self.assertIn("Shopee System Error", caught.exception.detail)
            run = await session.scalar(select(ScanRun))
            self.assertEqual(run.status.value, "failed")
            self.assertIn("Shopee System Error", run.error_message)

    async def test_bad_import_is_saved_and_can_be_retried(self):
        async with self.sessions() as session:
            batch = await self.create(session)
            with patch(
                "app.api.v1.link_imports.importer.import_url", new_callable=AsyncMock
            ) as importer:
                importer.side_effect = ProductImportError("Sem dados")
                result = await import_item(batch["id"], batch["items"][0]["id"], self.user, session)
            self.assertEqual(result["items"][0]["error"], "Sem dados")
            self.assertIsNone(result["items"][0]["offer_id"])

    async def test_ownership_validation_and_duplicate_links(self):
        async with self.sessions() as session:
            batch = await self.create(session, "https://meli.la/a\n\nhttps://meli.la/a")
            self.assertEqual(len(batch["items"]), 1)
            with self.assertRaises(HTTPException) as caught:
                await get_batch(batch["id"], self.other, session)
            self.assertEqual(caught.exception.status_code, 404)
            with self.assertRaises(HTTPException):
                await self.create(session, "https://mercadolivre.com.br.evil.test/a")
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(LinkImportItem)), 1
            )

    async def test_queue_pause_cancellation_editing_and_no_cross_schedule_send(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            item_id = batch["items"][0]["id"]
            data = EnqueueIn(item_ids=[item_id], destination_ids=[self.dest.id])
            await enqueue(batch["id"], data, self.user, session)
            await enqueue(batch["id"], data, self.user, session)
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(PublicationQueue)), 1
            )
            self.assertEqual(await process_publication_queue(session), 0)
            # A scheduled Shopee run using force must leave this batch alone.
            self.assertEqual(
                await process_publication_queue(session, user_id=self.user.id, force=True), 0
            )
            await save_settings(batch["id"], SettingsIn(enabled=True), self.user, session)
            with self.assertRaises(HTTPException):
                await edit_message(
                    batch["id"], item_id, MessageIn(text="Edição"), self.user, session
                )
            await save_settings(batch["id"], SettingsIn(enabled=False), self.user, session)
            result = await edit_message(
                batch["id"],
                item_id,
                MessageIn(text="Oferta https://meli.la/test"),
                self.user,
                session,
            )
            self.assertEqual(result["items"][0]["message"], "Oferta https://meli.la/test")
            result = await cancel_item(batch["id"], item_id, self.user, session)
            self.assertEqual(result["items"][0]["queue"][0]["status"], "cancelled")

    async def test_send_now_uses_edited_text_and_is_idempotent(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            item_id = batch["items"][0]["id"]
            await edit_message(
                batch["id"],
                item_id,
                MessageIn(text="Minha oferta https://meli.la/test"),
                self.user,
                session,
            )
            data = EnqueueIn(item_ids=[item_id], destination_ids=[self.dest.id], send_now=True)
            with (
                patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send,
                patch("app.services.automation.decrypt_token", return_value="test"),
            ):
                send.return_value = "42"
                result = await enqueue(batch["id"], data, self.user, session)
                repeated = await enqueue(batch["id"], data, self.user, session)
                self.assertEqual(result["sent"], 1)
                self.assertEqual(repeated["sent"], 0)
                self.assertEqual(send.await_count, 1)
                self.assertEqual(send.call_args.args[2], "Minha oferta https://meli.la/test")

    async def test_automatic_sends_without_global_automation_settings(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            await enqueue(
                batch["id"],
                EnqueueIn(item_ids=[batch["items"][0]["id"]], destination_ids=[self.dest.id]),
                self.user,
                session,
            )
            await save_settings(batch["id"], SettingsIn(enabled=True), self.user, session)
            with (
                patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send,
                patch("app.services.automation.decrypt_token", return_value="test"),
            ):
                send.return_value = "42"
                self.assertEqual(await process_publication_queue(session), 1)

    async def test_automatic_respects_window_and_interval(self):
        async with self.sessions() as session:
            first = await self.imported(session)
            second = await self.create(session, "https://meli.la/another")
            with patch(
                "app.api.v1.link_imports.importer.import_url", new_callable=AsyncMock
            ) as importer:
                importer.return_value = ImportedProduct(
                    marketplace="mercado_livre",
                    external_id="MLB456",
                    title="Outro fone",
                    image_url="https://example.test/b.jpg",
                    product_url="https://produto.mercadolivre.com.br/MLB-456",
                    price=Decimal("150"),
                )
                second = await import_item(
                    second["id"], second["items"][0]["id"], self.user, session
                )
            for batch in (first, second):
                await enqueue(
                    batch["id"],
                    EnqueueIn(item_ids=[batch["items"][0]["id"]], destination_ids=[self.dest.id]),
                    self.user,
                    session,
                )
                await save_settings(
                    batch["id"],
                    SettingsIn(
                        enabled=True, minimum_interval_minutes=60, maximum_interval_minutes=60
                    ),
                    self.user,
                    session,
                )
            from zoneinfo import ZoneInfo

            local = datetime.now(ZoneInfo("America/Sao_Paulo"))
            minute = local.hour * 60 + local.minute
            # The permitted window begins two hours from now.
            for batch in (first, second):
                await save_settings(
                    batch["id"],
                    SettingsIn(
                        enabled=True,
                        run_all_day=False,
                        allowed_start_minute=(minute + 120) % 1440,
                        allowed_end_minute=(minute + 180) % 1440,
                    ),
                    self.user,
                    session,
                )
            with (
                patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send,
                patch("app.services.automation.decrypt_token", return_value="test"),
            ):
                send.return_value = "42"
                self.assertEqual(await process_publication_queue(session), 0)
                for batch in (first, second):
                    await save_settings(
                        batch["id"],
                        SettingsIn(
                            enabled=True, minimum_interval_minutes=60, maximum_interval_minutes=60
                        ),
                        self.user,
                        session,
                    )
                self.assertEqual(await process_publication_queue(session), 1)
                self.assertEqual(await process_publication_queue(session), 0)
                self.assertEqual(send.await_count, 1)

    async def test_failed_send_stays_visible_and_can_be_retried(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            data = EnqueueIn(
                item_ids=[batch["items"][0]["id"]], destination_ids=[self.dest.id], send_now=True
            )
            with (
                patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send,
                patch("app.services.automation.decrypt_token", return_value="test"),
            ):
                send.side_effect = TelegramError("Falha simulada")
                result = await enqueue(batch["id"], data, self.user, session)
                self.assertEqual(result["sent"], 0)
                self.assertEqual(result["batch"]["items"][0]["queue"][0]["error"], "Falha simulada")
                self.assertEqual(await process_publication_queue(session), 0)
                send.side_effect = None
                send.return_value = "42"
                result = await enqueue(batch["id"], data, self.user, session)
                self.assertEqual(result["sent"], 1)
                self.assertIsNone(result["batch"]["items"][0]["queue"][0]["error"])

    async def test_unknown_delivery_requires_manual_resolution(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            data = EnqueueIn(item_ids=[batch["items"][0]["id"]], destination_ids=[self.dest.id], send_now=True)
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock) as send, patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                send.side_effect = TelegramDeliveryUnknown("Confira o canal")
                await enqueue(batch["id"], data, self.user, session)
                row = await session.scalar(select(PublicationQueue))
                self.assertEqual(row.status, QueueStatus.processing)
                await enqueue(batch["id"], data, self.user, session)
                self.assertEqual(send.await_count, 1)
                with self.assertRaises(HTTPException):
                    await queue_action(row.id, QueueAction(action="retry"), self.user, session)
                with self.assertRaises(HTTPException):
                    await queue_action(row.id, QueueAction(action="confirm_sent"), self.user, session)
                row.locked_at = datetime.now(UTC) - timedelta(minutes=6)
                await session.commit()
                rows = await publication_queue(self.user, session)
                self.assertEqual(rows[0]["delay_reason"], "delivery_unknown")
                await queue_action(row.id, QueueAction(action="confirm_sent"), self.user, session)
                self.assertEqual(row.status, QueueStatus.completed)
                publication = await session.scalar(select(Publication))
                self.assertEqual(publication.status, PublicationStatus.sent)
                await enqueue(batch["id"], data, self.user, session)
                self.assertEqual(send.await_count, 1)

    async def test_crash_after_send_keeps_durable_claim(self):
        async with self.sessions() as session:
            batch = await self.imported(session)
            data = EnqueueIn(item_ids=[batch["items"][0]["id"]], destination_ids=[self.dest.id], send_now=True)

            async def crash(*args):
                # Simulate process termination after Telegram receives the request.
                raise SystemExit("worker stopped")

            with patch("app.services.automation.telegram.send", side_effect=crash) as send, patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                with self.assertRaises(SystemExit):
                    await enqueue(batch["id"], data, self.user, session)
                await session.rollback()
        async with self.sessions() as session:
            row = await session.scalar(select(PublicationQueue))
            self.assertEqual(row.status, QueueStatus.processing)
            self.assertEqual((await session.scalar(select(Publication))).status, PublicationStatus.sending)
            row.locked_at = datetime.now(UTC) - timedelta(minutes=6)
            await session.commit()
            await queue_action(row.id, QueueAction(action="confirm_not_sent"), self.user, session)
            self.assertEqual(row.status, QueueStatus.failed)
            with patch("app.services.automation.telegram.send", new_callable=AsyncMock, return_value="42") as send, patch(
                "app.services.automation.decrypt_token", return_value="test"
            ):
                await queue_action(row.id, QueueAction(action="send"), self.user, session)
                self.assertEqual(send.await_count, 1)
                self.assertEqual(row.status, QueueStatus.completed)

    def test_rejects_invalid_schedule(self):
        for data in (
            {"minimum_interval_minutes": 0},
            {"minimum_interval_minutes": 30, "maximum_interval_minutes": 15},
            {"run_all_day": False, "allowed_start_minute": 0, "allowed_end_minute": 0},
        ):
            with self.assertRaises(ValidationError):
                SettingsIn(**data)


@unittest.skipUnless(
    os.environ.get("TEST_DATABASE_URL", "").rsplit("/", 1)[-1] == "codex_miner_test",
    "Use the dedicated codex_miner_test PostgreSQL database",
)
class PostgresLinkImportsTests(LinkImportsTests):
    database_url = os.environ.get("TEST_DATABASE_URL", "")

    async def test_concurrent_workers_do_not_send_while_bot_has_inflight_item(self):
        started, release = asyncio.Event(), asyncio.Event()
        async with self.sessions() as session:
            batch = await self.imported(session)
            await enqueue(batch["id"], EnqueueIn(item_ids=[batch["items"][0]["id"]],
                          destination_ids=[self.dest.id]), self.user, session)
            original = await session.scalar(select(PublicationQueue))
            extra = PublicationQueue(user_id=self.user.id, link_batch_id=batch["id"],
                offer_id=original.offer_id, bot_id=original.bot_id, destination_id=original.destination_id,
                idempotency_key="concurrent-test", available_at=datetime.now(UTC), status=QueueStatus.pending)
            session.add(extra)
            await session.commit()
            first_id, second_id = original.id, extra.id

        async def slow_send(*args):
            started.set()
            await release.wait()
            return "42"

        async def worker(identity):
            async with self.sessions() as session:
                return await process_publication_queue(session, queue_ids=[identity],
                    link_batch_id=batch["id"], user_id=self.user.id, force=True)

        with patch("app.services.automation.telegram.send", side_effect=slow_send) as send, patch(
            "app.services.automation.decrypt_token", return_value="test"
        ):
            task = asyncio.create_task(worker(first_id))
            try:
                await asyncio.wait_for(started.wait(), timeout=10)
                self.assertEqual(await asyncio.wait_for(worker(first_id), timeout=10), 0)
                self.assertEqual(await asyncio.wait_for(worker(second_id), timeout=10), 0)
                self.assertEqual(send.await_count, 1)
            finally:
                release.set()
                await asyncio.wait_for(task, timeout=10)
