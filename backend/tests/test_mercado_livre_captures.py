"""SQLite verifies the capture-to-offer workflow; PostgreSQL locking needs its own DB tests."""

import unittest
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1.mercado_livre import VersionIn, clear_capture, edit_capture
from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    Base,
    CandidateStatus,
    MercadoLivreCapture,
    Offer,
    ProductCandidate,
    PublicationQueue,
    User,
)
from app.services.affiliate_batches import process_batch, selection_items
from app.services.mercado_livre_captures import (
    CapturedProduct,
    CaptureIn,
    CaptureUpdate,
    owned_capture,
    prepare_capture,
    product_identity,
    save_capture,
)


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kwargs):
    return "JSON"


def payload(**overrides):
    return {
        "capture_key": uuid4(),
        "name": "Achados",
        "source_url": "https://lista.mercadolivre.com.br/fones",
        "items": [
            {
                "product_url": "https://produto.mercadolivre.com.br/MLB-123-fone-_JM?tracking=1",
                "title": "Fone",
                "price": None,
                "image_url": "",
            }
        ],
        **overrides,
    }


class CaptureValidationTests(unittest.TestCase):
    def test_links_only_capture_and_tracking_cleanup(self):
        capture = CaptureIn(**payload())
        self.assertIsNone(capture.items[0].price)
        self.assertNotIn("?", capture.items[0].product_url)

    def test_catalog_identity_is_not_an_item(self):
        self.assertEqual(
            product_identity("https://www.mercadolivre.com.br/fone/p/MLB123?x=1")[0],
            "catalog:MLB123",
        )
        identity, url = product_identity(
            "https://www.mercadolivre.com.br/p/MLB123?wid=MLB456&tracking=1"
        )
        self.assertEqual(identity, "MLB456")
        self.assertTrue(url.endswith("?wid=MLB456"))

    def test_rejects_duplicates_even_with_different_tracking(self):
        row = payload()["items"][0]
        with self.assertRaises(ValidationError):
            CaptureIn(**payload(items=[row, {**row, "product_url": row["product_url"] + "&x=2"}]))

    def test_rejects_more_than_thirty_and_empty(self):
        for count in (0, 31):
            with self.assertRaises(ValidationError):
                CaptureIn(**payload(items=payload()["items"] * count))

    def test_rejects_untrusted_links_and_invalid_prices(self):
        row = payload()["items"][0]
        for change in (
            {"product_url": "javascript:alert(1)"},
            {"product_url": "https://mercadolivre.com.br.evil.test/MLB-123"},
            {"product_url": "https://user:pass@produto.mercadolivre.com.br/MLB-123"},
            {"product_url": "https://lista.mercadolivre.com.br/fones"},
            {"image_url": "https://evil.test/a.jpg"},
            {"price": "NaN"},
            {"price": "Infinity"},
            {"price": "-1"},
            {"price": "0"},
            {"price": "1.999"},
            {"price": "10000000000"},
            {"title": " "},
            {"official_item": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                CapturedProduct(**{**row, **change})


class CaptureWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as session:
            self.user = User(email="capture@test.local", password_hash="test", is_active=True)
            self.other = User(email="other@test.local", password_hash="test", is_active=True)
            session.add_all([self.user, self.other])
            await session.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_clear_checks_owner_and_version_before_removing_capture(self):
        async with self.sessions() as session:
            capture = await save_capture(session, self.user.id, CaptureIn(**payload()))
            await session.commit()
            with self.assertRaises(HTTPException) as denied:
                await clear_capture(capture.id, VersionIn(version=1), self.other, session)
            self.assertEqual(denied.exception.status_code, 404)
            with self.assertRaises(HTTPException) as stale:
                await clear_capture(capture.id, VersionIn(version=2), self.user, session)
            self.assertEqual(stale.exception.status_code, 409)
            self.assertIsNotNone(await session.get(MercadoLivreCapture, capture.id))
            await clear_capture(capture.id, VersionIn(version=1), self.user, session)
            self.assertIsNone(await session.get(MercadoLivreCapture, capture.id))

    async def test_links_only_save_is_idempotent_and_owned(self):
        data = CaptureIn(**payload())
        async with self.sessions() as session:
            first = await save_capture(session, self.user.id, data)
            await session.commit()
            repeat = await save_capture(session, self.user.id, data)
            self.assertEqual(first.id, repeat.id)
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(MercadoLivreCapture)), 1
            )
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(ProductCandidate)), 0
            )
            with self.assertRaises(HTTPException) as missing:
                await owned_capture(session, first.id, self.other.id)
            self.assertEqual(missing.exception.status_code, 404)
            with self.assertRaises(HTTPException) as incomplete:
                await prepare_capture(session, first.id, self.user.id, first.version)
            self.assertEqual(incomplete.exception.status_code, 422)
            other = await save_capture(session, self.other.id, data)
            self.assertNotEqual(first.id, other.id)

    async def test_repeated_key_with_changed_content_is_rejected(self):
        data = CaptureIn(**payload())
        async with self.sessions() as session:
            await save_capture(session, self.user.id, data)
            await session.commit()
            with self.assertRaises(HTTPException) as conflict:
                await save_capture(session, self.user.id, data.model_copy(update={"name": "Outro"}))
            self.assertEqual(conflict.exception.status_code, 409)

    async def test_review_prepare_and_affiliate_links_create_one_offer_without_queue(self):
        async with self.sessions() as session:
            capture = await save_capture(session, self.user.id, CaptureIn(**payload()))
            await session.commit()
            updated = await edit_capture(
                capture.id,
                CaptureUpdate(
                    name=capture.name,
                    version=1,
                    items=[{**capture.items[0], "price": "89.90"}],
                ),
                self.user,
                session,
            )
            self.assertEqual(updated["version"], 2)
            with self.assertRaises(HTTPException):
                await prepare_capture(session, capture.id, self.user.id, 1)
            selection_id = await prepare_capture(session, capture.id, self.user.id, 2)
            await session.commit()
            self.assertEqual(
                await prepare_capture(session, capture.id, self.user.id, 2), selection_id
            )
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(AffiliateSelection)), 1
            )
            items = await selection_items(session, selection_id)
            self.assertEqual(items[0].snapshot["metadata"]["source"], "browser_extension")
            self.assertFalse(items[0].snapshot["metadata"]["official_item"])
            batch = await session.scalar(
                select(AffiliateBatch).where(AffiliateBatch.selection_id == selection_id)
            )
            await process_batch(session, batch.id, self.user.id, "https://meli.la/abc", [])
            await session.commit()
            offer = await session.scalar(select(Offer))
            self.assertEqual(offer.price_snapshot, Decimal("89.90"))
            self.assertIn("89,90", offer.generated_text)
            self.assertIn("https://meli.la/abc", offer.generated_text)
            self.assertEqual(
                await session.scalar(select(func.count()).select_from(PublicationQueue)), 0
            )
            await process_batch(session, batch.id, self.user.id, "https://meli.la/abc", [])
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 1)
            with self.assertRaises(HTTPException) as frozen:
                await edit_capture(
                    capture.id,
                    CaptureUpdate(name="Mudança", version=capture.version, items=capture.items),
                    self.user,
                    session,
                )
            self.assertEqual(frozen.exception.status_code, 409)

    async def test_existing_candidate_preserved_but_snapshot_uses_reviewed_price(self):
        async with self.sessions() as session:
            candidate = ProductCandidate(
                user_id=self.user.id,
                marketplace="mercado_livre",
                external_id="MLB123",
                title="Título anterior",
                current_price=Decimal("150"),
                image_url="",
                product_url="https://produto.mercadolivre.com.br/MLB-123",
                status=CandidateStatus.published,
                affiliate_url="https://meli.la/old",
                discovery_metadata={"official_item": True},
            )
            session.add(candidate)
            await session.commit()
            capture = await save_capture(
                session,
                self.user.id,
                CaptureIn(**payload(items=[{**payload()["items"][0], "price": "70"}])),
            )
            selection_id = await prepare_capture(session, capture.id, self.user.id, 1)
            await session.commit()
            await session.refresh(candidate)
            self.assertEqual(candidate.current_price, Decimal("150"))
            self.assertEqual(candidate.status, CandidateStatus.published)
            self.assertEqual(candidate.affiliate_url, "https://meli.la/old")
            items = await selection_items(session, selection_id)
            self.assertEqual(Decimal(items[0].snapshot["price"]), Decimal("70"))
            self.assertEqual(items[0].candidate_id, candidate.id)
