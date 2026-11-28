import json
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1.shein import LinksIn, preview_links
from app.db.base import Base, CandidateStatus, ProductCandidate, User
from app.schemas import CandidateOut
from app.services.product_import import ImportedProduct, ProductImporter, ProductImportError
from app.services.shein_captures import SheinCapture, import_capture


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kwargs):
    return "JSON"


def payload(**changes):
    item = {
        "product_url": "https://br.shein.com/Conjunto-p-534971431.html?tracking=1",
        "title": "Conjunto feminino",
        "price": "47.92",
        "original_price": "79.90",
        "image_url": "https://img.ltwebstatic.com/product.jpg",
        "sales_count": 2400,
        "national_shipping": True,
        **changes,
    }
    return {
        "source_url": "https://br.shein.com/Women-Two-piece-Outfits-c-1780.html",
        "items": [item],
    }


class ValidationTests(unittest.TestCase):
    def test_estimates_missing_original_from_discount(self):
        for price, discount, expected in [("50", 50, "100.00"), ("70.67", 30, "100.96"), ("0.01", 1, None), ("50", 0, None), ("50", 100, None)]:
            product = SheinCapture(**payload(price=price, original_price=None, discount_percentage=discount)).items[0]
            self.assertEqual(product.original_price, Decimal(expected) if expected else None)
            self.assertEqual(product.original_price_estimated, expected is not None)

    def test_preserves_direct_original_and_recalculates_estimate(self):
        official = SheinCapture(**payload(price="50", original_price="120", discount_percentage=50)).items[0]
        self.assertEqual(official.original_price, Decimal("120"))
        self.assertFalse(official.original_price_estimated)
        estimate = SheinCapture(**payload(price="50", original_price="999", original_price_estimated=True, discount_percentage=50)).items[0]
        self.assertEqual(estimate.original_price, Decimal("100.00"))

    def test_product_identity_and_currency(self):
        product = SheinCapture(**payload()).items[0]
        self.assertEqual(product.product_url, "https://br.shein.com/Conjunto-p-534971431.html")
        for changes in (
            {"price": None},
            {"price": "NaN"},
            {"currency": "USD"},
            {"original_price": "20"},
            {"sales_count": -1},
            {"product_url": "https://shein.com.evil.test/Product-p-123.html"},
            {"product_url": "https://br.shein.com/Category-c-123.html"},
            {"image_url": "https://evil.test/product.jpg"},
            {"affiliate_url": "https://shein.com.evil.test/affiliate"},
            {"affiliate_url": "https://br.shein.com/Outro-p-123.html"},
            {"share_text": "Mensagem sem o link afiliado"},
            {
                "affiliate_url": "https://onelink.shein.com/test",
                "share_text": "Mensagem com outro link",
            },
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                SheinCapture(**payload(**changes))

    def test_duplicates_and_batch_limits(self):
        data = payload()
        data["items"] *= 2
        with self.assertRaises(ValidationError):
            SheinCapture(**data)
        data["items"] *= 51
        with self.assertRaises(ValidationError):
            SheinCapture(**data)


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_pasted_links_return_partial_success_without_saving(self):
        product = ImportedProduct(
            "shein",
            "534971431",
            "Conjunto feminino",
            "https://img.ltwebstatic.com/product.jpg",
            "https://br.shein.com/Conjunto-p-534971431.html",
            Decimal("47.92"),
        )
        with patch("app.api.v1.shein.ProductImporter") as importer:
            importer.return_value.import_url = AsyncMock(
                side_effect=[product, ProductImportError("Leitura bloqueada")]
            )
            result = await preview_links(
                LinksIn(text="https://onelink.shein.com/one\nhttps://onelink.shein.com/two"),
                user=None,
            )
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["affiliate_url"], "https://onelink.shein.com/one")
        self.assertEqual(result["errors"][0]["url"], "https://onelink.shein.com/two")

    async def test_invalid_paste_is_rejected_before_fetching(self):
        with patch("app.api.v1.shein.ProductImporter") as importer:
            with self.assertRaises(HTTPException):
                await preview_links(LinksIn(text="https://shein.com.evil.test/product"), user=None)
            importer.assert_not_called()


class ImportTests(unittest.IsolatedAsyncioTestCase):
    async def test_estimated_original_reaches_review_and_ganhe_message(self):
        link = "https://onelink.shein.com/test"
        capture = SheinCapture(**payload(price="70.67", original_price=None,
            discount_percentage=30, affiliate_url=link, share_text=f"Oferta R$70,67\n{link}"))
        async with self.sessions() as session:
            await import_capture(session, self.user_id, capture)
            candidate = await session.scalar(select(ProductCandidate))
            self.assertEqual(candidate.original_price, Decimal("100.96"))
            self.assertEqual(candidate.discount_percentage, 30)
            self.assertTrue(candidate.discovery_metadata["original_price_estimated"])
            self.assertEqual(candidate.discovery_metadata["shein_share_text"], capture.items[0].share_text)
            self.assertIn("De: R$ 100,96 (estimado)", candidate.message_text)
            self.assertIn(link, candidate.message_text)

    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.sessions() as session:
            user = User(email="shein@test.local", password_hash="test", is_active=True)
            session.add(user)
            await session.commit()
            self.user_id = user.id

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_import_retry_and_preserve_reviewed_products(self):
        async with self.sessions() as session:
            capture = SheinCapture(**payload())
            self.assertEqual(
                await import_capture(session, self.user_id, capture), {"imported": 1, "skipped": 0}
            )
            candidate = await session.scalar(select(ProductCandidate))
            self.assertEqual(candidate.status, CandidateStatus.pending_review)
            self.assertIsNone(candidate.affiliate_url)
            self.assertEqual(candidate.external_id, "534971431")
            self.assertEqual(candidate.discount_percentage, 40)
            self.assertTrue(candidate.discovery_metadata["national_shipping"])
            self.assertEqual(CandidateOut.model_validate(candidate).marketplace, "shein")
            candidate.title = "Título revisado"
            candidate.status = CandidateStatus.approved
            await session.commit()
            self.assertEqual(
                await import_capture(session, self.user_id, capture), {"imported": 0, "skipped": 1}
            )
            await session.refresh(candidate)
            self.assertEqual(candidate.title, "Título revisado")
            self.assertEqual(candidate.status, CandidateStatus.approved)

    async def test_same_product_can_be_imported_by_another_user(self):
        async with self.sessions() as session:
            other = User(email="other@test.local", password_hash="test", is_active=True)
            session.add(other)
            await session.commit()
            capture = SheinCapture(**payload(image_url="", original_price=None))
            await import_capture(session, self.user_id, capture)
            self.assertEqual(
                await import_capture(session, other.id, capture), {"imported": 1, "skipped": 0}
            )

    async def test_affiliate_return_updates_pending_and_preserves_approved(self):
        async with self.sessions() as session:
            await import_capture(session, self.user_id, SheinCapture(**payload()))
            candidate = await session.scalar(select(ProductCandidate))
            candidate.title = "Título editado"
            await session.commit()
            capture = SheinCapture(**payload(affiliate_url="https://onelink.shein.com/test"))
            result = await import_capture(session, self.user_id, capture)
            self.assertEqual(result, {"imported": 0, "skipped": 0, "updated": 1})
            await session.refresh(candidate)
            self.assertEqual(candidate.title, "Título editado")
            self.assertEqual(candidate.affiliate_url, "https://onelink.shein.com/test")
            self.assertIn(candidate.affiliate_url, candidate.message_text)
            candidate.status = CandidateStatus.approved
            await session.commit()
            result = await import_capture(
                session,
                self.user_id,
                SheinCapture(**payload(affiliate_url="https://onelink.shein.com/other")),
            )
            self.assertEqual(result, {"imported": 0, "skipped": 1})
            self.assertEqual(candidate.affiliate_url, "https://onelink.shein.com/test")

    async def test_ganhe_capture_keeps_official_message_and_link(self):
        link = "https://onelink.shein.com/generated?tracking=preserved"
        text = f"Conjunto feminino\nPor R$47,92\n{link}"
        async with self.sessions() as session:
            await import_capture(
                session, self.user_id, SheinCapture(**payload(affiliate_url=link, share_text=text))
            )
            candidate = await session.scalar(select(ProductCandidate))
            self.assertEqual(candidate.message_text, text)
            self.assertEqual(candidate.discovery_metadata["shein_share_text"], text)
            self.assertEqual(candidate.affiliate_url, link)

    async def test_shein_pasted_link_preserves_identity_and_rejects_foreign_currency(self):
        data = {
            "@type": "Product",
            "name": "Conjunto feminino",
            "image": "https://img.ltwebstatic.com/product.jpg",
            "offers": {"price": "47.92", "priceCurrency": "BRL"},
        }
        importer = ProductImporter()
        url = "https://br.shein.com/Conjunto-p-534971431.html"
        with patch.object(
            importer,
            "_download",
            new=AsyncMock(
                return_value=(
                    url,
                    f'<script type="application/ld+json">{json.dumps(data)}</script>',
                )
            ),
        ):
            product = await importer.import_url("https://onelink.shein.com/test")
        self.assertEqual(product.marketplace, "shein")
        self.assertEqual(product.external_id, "534971431")
        data["offers"]["priceCurrency"] = "USD"
        with patch.object(
            importer,
            "_download",
            new=AsyncMock(
                return_value=(
                    url,
                    f'<script type="application/ld+json">{json.dumps(data)}</script>',
                )
            ),
        ):
            with self.assertRaises(ProductImportError):
                await importer.import_url("https://onelink.shein.com/test")
