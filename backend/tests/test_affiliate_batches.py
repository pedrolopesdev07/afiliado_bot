import os
import unittest
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.mercado_livre import SelectionItemsIn, update_items
from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    AffiliateSelectionItem,
    Base,
    Offer,
    Product,
    ProductCandidate,
    PublicationQueue,
    User,
)
from app.services.affiliate_batches import (
    candidate_snapshot,
    freeze_selection,
    owned_selection,
    parse_links,
    process_batch,
    selection_items,
)


class LinkValidationTests(unittest.TestCase):
    def test_preserves_order_and_query_strings(self):
        links = ["https://meli.la/B?x=1&y=2", "https://meli.la/A"]
        self.assertEqual(parse_links("  " + "\r\n".join(links) + "\r\n", 2), links)

    def test_count_mismatch_and_internal_blank(self):
        for text, count in [
            ("https://meli.la/a", 2),
            ("https://meli.la/a\n\nhttps://meli.la/b", 3),
        ]:
            with self.assertRaises(HTTPException):
                parse_links(text, count)

    def test_rejects_unsafe_or_foreign_urls(self):
        for url in [
            "javascript:alert(1)",
            "https://meli.la.evil.test/x",
            "https://evil.test/meli.la",
            "https://user:pass@meli.la/a",
            "https://meli.la:123/a",
            "https://meli.la/a b",
        ]:
            with self.assertRaises(HTTPException):
                parse_links(url, 1)


TEST_URL = os.environ.get("TEST_DATABASE_URL", "")


@unittest.skipUnless(
    TEST_URL and TEST_URL.rsplit("/", 1)[-1] == "codex_miner_test",
    "Use the dedicated codex_miner_test PostgreSQL database",
)
class BatchDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine(TEST_URL)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as session:
            self.user = User(email="miner@test.local", password_hash="test")
            self.other = User(email="other@test.local", password_hash="test")
            session.add_all([self.user, self.other])
            await session.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def make_selection(self, count=3):
        async with self.sessions() as session:
            selection = AffiliateSelection(user_id=self.user.id, name="Test")
            session.add(selection)
            await session.flush()
            for index in range(count):
                candidate = ProductCandidate(
                    user_id=self.user.id,
                    marketplace="mercado_livre",
                    external_id=f"MLB{1000 + index}",
                    title=f"Produto {index}",
                    product_url=f"https://produto.mercadolivre.com.br/MLB-{1000 + index}",
                    image_url="https://http2.mlstatic.com/image.jpg",
                    current_price=Decimal("99.90"),
                    discovery_metadata={"available": True, "official_item": True},
                )
                session.add(candidate)
                await session.flush()
                session.add(
                    AffiliateSelectionItem(
                        selection_id=selection.id,
                        candidate_id=candidate.id,
                        sequence=index + 1,
                        snapshot=candidate_snapshot(candidate),
                    )
                )
            await session.commit()
            return selection.id

    async def freeze(self, selection_id):
        async with self.sessions() as session:
            row = await owned_selection(session, selection_id, self.user.id, lock=True)
            await freeze_selection(session, row, row.version)
            await session.commit()
            return list(
                (
                    await session.scalars(
                        select(AffiliateBatch)
                        .where(AffiliateBatch.selection_id == selection_id)
                        .order_by(AffiliateBatch.number)
                    )
                ).all()
            )

    async def test_batch_sizes_and_stable_generation(self):
        for count, sizes in [
            (30, [30]),
            (31, [30, 1]),
            (87, [30, 30, 27]),
            (200, [30, 30, 30, 30, 30, 30, 20]),
        ]:
            # Independent fixtures retain the same canonical item IDs, so use fresh candidates each round.
            async with self.engine.begin() as connection:
                await connection.run_sync(Base.metadata.drop_all)
                await connection.run_sync(Base.metadata.create_all)
            async with self.sessions() as session:
                session.add(User(id=self.user.id, email="miner@test.local", password_hash="test"))
                await session.commit()
            selection_id = await self.make_selection(count)
            batches = await self.freeze(selection_id)
            async with self.sessions() as session:
                items = await selection_items(session, selection_id)
                self.assertEqual(
                    [sum(item.batch_id == batch.id for item in items) for batch in batches], sizes
                )
                self.assertEqual([item.sequence for item in items], list(range(1, count + 1)))
            repeated = await self.freeze(selection_id)
            self.assertEqual([row.id for row in batches], [row.id for row in repeated])

    async def test_order_version_and_owner(self):
        selection_id = await self.make_selection()
        async with self.sessions() as session:
            items = await selection_items(session, selection_id)
            ids = [item.candidate_id for item in reversed(items)]
            result = await update_items(
                selection_id, SelectionItemsIn(version=1, candidate_ids=ids), self.user, session
            )
            self.assertEqual([row["candidate_id"] for row in result["items"]], ids)
            with self.assertRaises(HTTPException) as conflict:
                await update_items(
                    selection_id, SelectionItemsIn(version=1, candidate_ids=ids), self.user, session
                )
            self.assertEqual(conflict.exception.status_code, 409)
            await session.rollback()
            with self.assertRaises(HTTPException) as forbidden:
                await owned_selection(session, selection_id, self.other.id)
            self.assertEqual(forbidden.exception.status_code, 404)

    async def test_atomic_count_conflict_and_idempotency(self):
        selection_id = await self.make_selection()
        batch = (await self.freeze(selection_id))[0]
        links = "\n".join(f"https://meli.la/link{index}" for index in range(3))
        async with self.sessions() as session:
            with self.assertRaises(HTTPException):
                await process_batch(session, batch.id, self.user.id, "https://meli.la/one", [])
            await session.rollback()
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)
            items = await selection_items(session, selection_id)
            first = await session.get(ProductCandidate, items[0].candidate_id)
            first.affiliate_url = "https://meli.la/existing"
            await session.commit()
            with self.assertRaises(HTTPException) as conflict:
                await process_batch(session, batch.id, self.user.id, links, [])
            self.assertEqual(conflict.exception.detail["code"], "AFFILIATE_LINK_CONFLICT")
            await session.rollback()
            first_id = (await selection_items(session, selection_id))[0].candidate_id
            await process_batch(session, batch.id, self.user.id, links, [first_id])
            await session.commit()
            offers = (await session.scalars(select(Offer))).all()
            self.assertEqual(len(offers), 3)
            self.assertTrue(all(offer.affiliate_url in offer.generated_text for offer in offers))
            self.assertTrue(all(offer.user_id == self.user.id for offer in offers))
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(PublicationQueue)), 0
            )
            await process_batch(session, batch.id, self.user.id, links, [])
            await session.commit()
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 3)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Product)), 3)
            with self.assertRaises(HTTPException):
                await process_batch(session, batch.id, self.other.id, links, [])

    async def test_failure_rolls_back_entire_batch(self):
        from unittest.mock import patch

        selection_id = await self.make_selection()
        batch = (await self.freeze(selection_id))[0]
        links = "\n".join(f"https://meli.la/link{index}" for index in range(3))
        async with self.sessions() as session:
            with patch(
                "app.services.affiliate_batches.CopyGenerator.generate",
                side_effect=["first", RuntimeError("failure")],
            ):
                with self.assertRaises(RuntimeError):
                    await process_batch(session, batch.id, self.user.id, links, [])
            await session.rollback()
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)
            candidates = (await session.scalars(select(ProductCandidate))).all()
            self.assertTrue(all(item.affiliate_url is None for item in candidates))

    async def test_concurrent_processing_creates_one_set_of_offers(self):
        import asyncio

        selection_id = await self.make_selection()
        batch = (await self.freeze(selection_id))[0]
        links = "\n".join(f"https://meli.la/link{index}" for index in range(3))

        async def process():
            async with self.sessions() as session:
                await process_batch(session, batch.id, self.user.id, links, [])
                await session.commit()

        await asyncio.gather(process(), process())
        async with self.sessions() as session:
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 3)

    async def test_migration_from_existing_schema(self):
        import importlib.util
        from pathlib import Path

        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import inspect, text

        path = Path(__file__).parents[1] / "alembic/versions/0012_affiliate_batches.py"
        spec = importlib.util.spec_from_file_location("batch_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        async with self.engine.begin() as connection:
            # Captures were introduced in 0013 and reference selections. They
            # must not be present in the pre-0012 fixture reconstructed here.
            await connection.execute(text("DROP TABLE mercado_livre_captures, aliexpress_captures"))
            await connection.execute(
                text(
                    "DROP TABLE affiliate_selection_items, affiliate_batches, affiliate_selections"
                )
            )
            await connection.execute(text("ALTER TABLE offers DROP COLUMN user_id"))
            await connection.execute(
                text("ALTER TABLE product_candidates DROP COLUMN discovery_metadata")
            )

            def upgrade(sync):
                with Operations.context(MigrationContext.configure(sync)):
                    migration.upgrade()
                self.assertIn("affiliate_batches", inspect(sync).get_table_names())
                self.assertIn(
                    "user_id", [column["name"] for column in inspect(sync).get_columns("offers")]
                )

            await connection.run_sync(upgrade)
