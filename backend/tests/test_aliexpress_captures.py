import unittest
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1 import aliexpress
from app.api.v1.mercado_livre import selections as ml_selections
from app.db.base import Base, Offer, Product, PublicationQueue, User
from app.services.aliexpress_captures import CaptureIn, parse_returned_links, product_identity


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kwargs):
    return "JSON"


def url(i):
    return f"https://www.aliexpress.com/item/{100000 + i}.html"


def tracking(i):
    return f"https://s.click.aliexpress.com/e/_test{i}"


def payload(count=1):
    return CaptureIn(capture_key=uuid4(), name="AliExpress", source_url="https://pt.aliexpress.com/w/wholesale-fones.html", items=[
        {"product_url": url(i), "title": f"Produto {i}", "price": "12.90", "image_url": "https://ae01.alicdn.com/test.jpg"}
        for i in range(count)
    ])


class ValidationTests(unittest.TestCase):
    def test_limits_domains_and_duplicate_identity(self):
        self.assertEqual(len(payload(150).items), 150)
        for count in (0, 151):
            with self.assertRaises(ValidationError):
                payload(count)
        for value in ("https://aliexpress.com.evil.test/item/123.html", "https://evilaliexpress.com/item/123.html", "https://u:p@aliexpress.com/item/123.html", "https://www.aliexpress.com/w/fones.html"):
            with self.assertRaises(ValueError):
                product_identity(value)
        data = payload().model_dump()
        data["items"].append({**data["items"][0], "product_url": url(0).replace("www.", "pt.") + "?tracking=1"})
        with self.assertRaises(ValidationError):
            CaptureIn(**data)

    def test_csv_bom_quotes_delimiters_and_shuffled_rows(self):
        for delimiter in (",", ";", "\t"):
            text = "\ufeffOriginal URL" + delimiter + "Tracking URL\r\n"
            text += "\r\n".join(f'"{url(i)}"{delimiter}"{tracking(i)}"' for i in (1, 0))
            self.assertEqual(parse_returned_links(text, [url(0), url(1)]), [tracking(0), tracking(1)])

    def test_csv_rejects_missing_duplicate_foreign_and_failed_rows(self):
        for text in (
            f"{url(0)},{tracking(0)}", f"{url(0)},{tracking(0)}\n{url(0)},{tracking(1)}",
            f"{url(0)},{tracking(0)}\n{url(2)},{tracking(1)}", f"{url(0)},{tracking(0)}\n{url(1)},error",
            f"{url(0)},{tracking(0)}\n{url(1)},https://evil.test/e/x",
            f"{url(0)},{tracking(0)}\n{url(1)},{tracking(0)}",
        ):
            with self.assertRaises(HTTPException):
                parse_returned_links(text, [url(0), url(1)])

    def test_single_column_requires_order_confirmation(self):
        text = "\n".join([tracking(0), tracking(1)])
        with self.assertRaises(HTTPException):
            parse_returned_links(text, [url(0), url(1)])
        self.assertEqual(parse_returned_links(text, [url(0), url(1)], confirmed_order=True), [tracking(0), tracking(1)])

    def test_portal_export_with_product_id_and_extra_columns(self):
        text = "Product ID,Product Name,Promotion Link,Status\n"
        text += f'100001,Fone,"{tracking(1)}",success\n'
        text += f'100000,Cabo,"{tracking(0)}",success\n'
        self.assertEqual(parse_returned_links(text, [url(0), url(1)]), [tracking(0), tracking(1)])

    def test_portal_export_with_tracking_column_requires_order_confirmation(self):
        text = f"Product name,Promotion Link\nFone,{tracking(0)}\nCabo,{tracking(1)}"
        with self.assertRaises(HTTPException):
            parse_returned_links(text, [url(0), url(1)])
        self.assertEqual(parse_returned_links(text, [url(0), url(1)], confirmed_order=True), [tracking(0), tracking(1)])

    def test_preserves_affiliate_query_string_as_data(self):
        link = tracking(0) + "?aff_fcid=abc123&aff_fsk=track-1&dp=payload%3Dsafe"
        self.assertEqual(parse_returned_links(link, [url(0)], confirmed_order=True), [link])


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as session:
            self.user = User(email="ali@test.local", password_hash="test", is_active=True)
            self.other = User(email="other@test.local", password_hash="test", is_active=True)
            session.add_all([self.user, self.other])
            await session.commit()

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_full_150_row_roundtrip_idempotency_and_isolation(self):
        async with self.sessions() as session:
            data = payload(150)
            capture = await aliexpress.create_capture(data, self.user, session)
            again = await aliexpress.create_capture(data, self.user, session)
            self.assertEqual(capture["id"], again["id"])
            with self.assertRaises(HTTPException) as denied:
                await aliexpress.get_capture(capture["id"], self.other, session)
            self.assertEqual(denied.exception.status_code, 404)
            result = await aliexpress.prepare_captured_batch(capture["id"], aliexpress.VersionIn(version=1), self.user, session)
            selection = await aliexpress.get_selection(result["selection_id"], self.user, session)
            self.assertEqual(selection["max_links_per_batch"], 150)
            self.assertEqual(len(selection["batches"]), 1)
            self.assertEqual(await ml_selections(self.user, session), [])
            self.assertEqual(len(await aliexpress.selections(self.user, session)), 1)
            csv = "Original URL,Tracking URL\n" + "\n".join(f"{url(i)},{tracking(i)}" for i in reversed(range(150)))
            batch_id = selection["batches"][0]["id"]
            completed = await aliexpress.receive_links(batch_id, aliexpress.LinksIn(text=csv), self.user, session)
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["items"][0]["affiliate_url"], tracking(0))
            self.assertIn(tracking(0), completed["items"][0]["message"])
            await aliexpress.receive_links(batch_id, aliexpress.LinksIn(text=csv), self.user, session)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 150)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Product).where(Product.marketplace == "aliexpress")), 150)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)
