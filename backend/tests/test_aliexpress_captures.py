import csv
import io
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1 import aliexpress
from app.api.v1.mercado_livre import selections as ml_selections
from app.db.base import (
    Base,
    CandidateStatus,
    Offer,
    Product,
    ProductCandidate,
    PublicationQueue,
    User,
)
from app.services.aliexpress_captures import (
    CaptureIn,
    parse_original_links,
    parse_products_csv,
    parse_returned_links,
    product_identity,
)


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



def products_csv(count=1, **changes):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["product_url", "title", "image_url", "price", "currency"])
    for i in range(count):
        item = {"product_url": url(i), "title": 'Fone, "Bluetooth"', "image_url": "https://ae01.alicdn.com/test.jpg", "price": "12.90", "currency": "BRL", **changes}
        writer.writerow(item.values())
    return "\ufeff" + stream.getvalue()

class ValidationTests(unittest.TestCase):
    def test_product_csv_preserves_details_and_requires_no_database(self):
        items = parse_products_csv(products_csv(2))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, 'Fone, "Bluetooth"')
        self.assertEqual(str(items[0].price), "12.90")
        self.assertEqual(items[1].product_url, url(1))
        missing = parse_products_csv(products_csv(price="", image_url=""))[0]
        self.assertIsNone(missing.price)
        self.assertEqual(missing.image_url, "")
        self.assertEqual(parse_products_csv(products_csv(title="'=1+2"))[0].title, "=1+2")

    def test_product_csv_rejects_wrong_files_and_invalid_fields(self):
        for text in (url(0), f"{url(0)},{tracking(0)}", products_csv(0), products_csv(151),
                     products_csv(currency="USD"), products_csv(price="12,90"), products_csv(price="NaN"),
                     products_csv(price="0"), products_csv(image_url="https://evil.test/image.jpg"),
                     products_csv(product_url=tracking(0)), products_csv(2, product_url=url(0))):
            with self.subTest(text=text[:100]), self.assertRaises(HTTPException):
                parse_products_csv(text)

    def test_partial_portal_return_preserves_product_identity_and_errors(self):
        errors = {}
        text = f'Original URL,Tracking ID,Tracking URL,Error Notes\n{url(2)},default,{tracking(2)},\n{url(1)},default,,Non-affiliate item\n'
        links = parse_returned_links(text, [url(i) for i in range(3)], errors=errors)
        self.assertEqual(links, [None, None, tracking(2)])
        self.assertIn("ausente", errors[url(0)])
        self.assertEqual(errors[url(1)], "Non-affiliate item")

    def test_partial_import_still_rejects_ambiguous_or_unrelated_returns(self):
        for text in (
            f'{url(0)},{tracking(0)}\n{url(0)},,failed',
            f'{url(0)},,failed\n{url(0)},{tracking(0)}',
            f'{url(9)},,failed',
            f'{url(0)},{tracking(0)}\n{url(1)},{tracking(0)}',
            f'{tracking(0)}\n{tracking(1)}',
            'Original URL,Tracking URL,Error Notes',
        ):
            with self.subTest(text=text), self.assertRaises(HTTPException):
                parse_returned_links(text, [url(0), url(1)], errors={})

    def test_explicit_error_blocks_even_a_tracking_url(self):
        errors = {}
        self.assertEqual(parse_returned_links(
            f'Original URL,Tracking URL,Error Notes\n{url(0)},{tracking(0)},Not eligible',
            [url(0)], errors=errors,
        ), [None])
        self.assertEqual(errors[url(0)], "Not eligible")

    def test_original_csv_preserves_order_and_rejects_wrong_files(self):
        self.assertEqual(parse_original_links(f'\ufeff"Links"\r\n"{url(1)}"\r\n"{url(0)}"\r\n'), [url(1), url(0)])
        self.assertEqual(parse_original_links(url(0)), [url(0)])
        for text in ("", "Header", tracking(0), f"{url(0)}\n{url(0)}", f"{url(0)},{tracking(0)}", "https://evil.test/item/100000.html", "\n".join(url(i) for i in range(151))):
            with self.assertRaises(HTTPException):
                parse_original_links(text)

    def test_original_export_explains_which_csv_to_import(self):
        for text in (url(0), f"Product URL\n{url(0)}\n{url(1)}"):
            with self.assertRaises(HTTPException) as error:
                parse_returned_links(text, [url(0), url(1)])
            self.assertIn("CSV devolvido pelo Ali", error.exception.detail)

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
    async def test_generated_ads_use_shared_queue_and_explicit_send_mode(self):
        from app.api.v1.automation import approve_candidate
        from app.api.v1.offer_workflow import offer_to_review
        from app.db.base import DestinationType, TelegramBot, TelegramDestination
        from app.schemas import CandidateApprove

        async with self.sessions() as session:
            bot = TelegramBot(user_id=self.user.id, name="Test", telegram_id="123", token_encrypted="test")
            session.add(bot)
            await session.flush()
            destination = TelegramDestination(user_id=self.user.id, bot_id=bot.id, name="Test channel", chat_id="123", destination_type=DestinationType.channel, bot_can_post=True)
            session.add(destination)
            await session.commit()
            capture = await aliexpress.create_capture(payload(2), self.user, session)
            result = await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(name="Routing", text="\n".join(f"{url(i)},{tracking(i)}" for i in range(2))), self.user, session)
            with patch("app.api.v1.automation.process_publication_queue", new_callable=AsyncMock) as send:
                for index, send_now in enumerate((False, True)):
                    candidate = await offer_to_review(result["items"][index]["offer_id"], self.user, session)
                    offer = await approve_candidate(candidate.id, CandidateApprove(destination_ids=[destination.id], send_now=send_now), self.user, session)
                    self.assertEqual(offer.affiliate_url, tracking(index))
                    queue = await session.scalar(select(PublicationQueue).where(PublicationQueue.offer_id == offer.id))
                    self.assertIsNotNone(queue)
                    self.assertIsNone(queue.link_batch_id)
                    self.assertEqual(queue.destination_id, destination.id)
                    self.assertEqual(send.await_count, int(send_now))
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 2)

    async def test_aliexpress_review_http_response_and_retry(self):
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        from app.api.deps import current_user
        from app.api.v1.offer_workflow import router
        from app.db.session import get_session

        async with self.sessions() as session:
            capture = await aliexpress.create_capture(payload(), self.user, session)
            result = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(
                name='HTTP review', text=f'{url(0)},{tracking(0)}',
            ), self.user, session)
            app = FastAPI()
            app.include_router(router, prefix='/api/v1')
            app.dependency_overrides[current_user] = lambda: self.user

            async def test_session():
                yield session

            app.dependency_overrides[get_session] = test_session
            async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url='http://test') as client:
                candidate_ids = []
                for _ in range(2):
                    response = await client.post(f'/api/v1/automation/offers/{result["items"][0]["offer_id"]}/review')
                    self.assertEqual(response.status_code, 200, response.text)
                    body = response.json()
                    self.assertEqual(body['marketplace'], 'aliexpress')
                    self.assertEqual(body['affiliate_url'], tracking(0))
                    self.assertEqual(body['status'], 'pending_review')
                    candidate_ids.append(body['id'])
                self.assertEqual(candidate_ids[0], candidate_ids[1])
            self.assertEqual(await session.scalar(select(func.count()).select_from(ProductCandidate)), 1)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)

    async def test_partial_capture_creates_only_valid_offer_and_persists_errors(self):
        async with self.sessions() as session:
            data = payload(3)
            data.items[0].price = data.items[1].price = None
            capture = await aliexpress.create_capture(data, self.user, session)
            text = f'Original URL,Tracking URL,Error Notes\n{url(2)},{tracking(2)},\n{url(1)},,Non-affiliate item'
            result = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(name='Partial', text=text), self.user, session)
            self.assertEqual(result['status'], 'completed')
            self.assertEqual([item['affiliate_url'] for item in result['items']], [tracking(2)])
            self.assertEqual(len(result['import_errors']), 2)
            saved = await aliexpress.get_capture(capture['id'], self.user, session)
            self.assertEqual(len(saved['items']), 3)
            self.assertEqual(saved['items'][1]['affiliate_error'], 'Non-affiliate item')
            reopened = await aliexpress.get_selection(result['id'], self.user, session)
            self.assertEqual(reopened['import_errors'], result['import_errors'])
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 1)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)

    async def test_partial_pending_review_keeps_errors_after_edit_and_resume(self):
        async with self.sessions() as session:
            data = payload(2)
            data.items[0].price = None
            capture = await aliexpress.create_capture(data, self.user, session)
            pending = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(
                name='Partial', text=f'Original URL,Tracking URL,Error Notes\n{url(0)},{tracking(0)},\n{url(1)},,Not eligible',
            ), self.user, session)
            self.assertEqual(pending['missing_prices'], 1)
            saved = await aliexpress.get_capture(capture['id'], self.user, session)
            saved['items'][0]['price'] = '20.00'
            saved['items'][1].pop('affiliate_error')
            await aliexpress.edit_capture(capture['id'], aliexpress.CaptureUpdate(name='Partial', version=saved['version'], items=saved['items']), self.user, session)
            result = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(name='Partial'), self.user, session)
            self.assertEqual(len(result['items']), 1)
            self.assertEqual(result['import_errors'][0]['error'], 'Not eligible')

    async def test_all_failed_capture_can_retry_without_creating_offers(self):
        async with self.sessions() as session:
            capture = await aliexpress.create_capture(payload(), self.user, session)
            failed = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(
                name='Retry', text=f'Original URL,Tracking URL,Error Notes\n{url(0)},,Not eligible',
            ), self.user, session)
            self.assertEqual(failed['status'], 'no_valid_links')
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)
            result = await aliexpress.import_capture_csv(capture['id'], aliexpress.CaptureCsvIn(
                name='Retry', text=f'{url(0)},{tracking(0)}',
            ), self.user, session)
            self.assertEqual(len(result['items']), 1)
            self.assertEqual(result['import_errors'], [])

    async def test_prepared_batch_skips_failed_items_and_is_idempotent(self):
        async with self.sessions() as session:
            capture = await aliexpress.create_capture(payload(3), self.user, session)
            prepared = await aliexpress.prepare_captured_batch(capture['id'], aliexpress.VersionIn(version=1), self.user, session)
            selection = await aliexpress.get_selection(prepared['selection_id'], self.user, session)
            batch_id = selection['batches'][0]['id']
            text = f'Original URL,Tracking URL,Error Notes\n{url(2)},{tracking(2)},\n{url(1)},,Not eligible'
            for _ in range(2):
                result = await aliexpress.receive_links(batch_id, aliexpress.LinksIn(text=text), self.user, session)
                self.assertIsNone(result['items'][0]['offer_id'])
                self.assertIsNone(result['items'][1]['offer_id'])
                self.assertEqual(result['items'][1]['snapshot']['affiliate_error'], 'Not eligible')
                self.assertIsNotNone(result['items'][2]['offer_id'])
            rejected = (await session.scalars(select(ProductCandidate).where(
                ProductCandidate.status == CandidateStatus.rejected,
            ))).all()
            self.assertEqual(len(rejected), 2)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 1)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)

    async def test_excluded_product_keeps_csv_order_and_does_not_create_offer(self):
        async with self.sessions() as session:
            data = payload(3)
            data.items[1].price = None
            data.items[1].excluded = True
            capture = await aliexpress.create_capture(data, self.user, session)
            result = await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(
                name="Sem o segundo produto", text="\n".join(tracking(i) for i in range(3)), confirmed_order=True,
            ), self.user, session)
            self.assertEqual(result["status"], "completed")
            self.assertEqual([row["affiliate_url"] for row in result["items"]], [tracking(0), tracking(2)])
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 2)

    async def test_csv_workflow_is_self_contained_and_preview_does_not_publish(self):
        async with self.sessions() as session:
            # No extension handoff and no previous captures in this account.
            capture = await aliexpress.import_original_csv(aliexpress.OriginalCsvIn(
                capture_key=uuid4(), name="CSV completo", text=products_csv(2),
            ), self.user, session)
            self.assertEqual(capture["items"][0]["title"], 'Fone, "Bluetooth"')
            self.assertEqual(capture["items"][0]["image_url"], "https://ae01.alicdn.com/test.jpg")
            self.assertEqual(capture["items"][0]["price"], "12.90")
            text = "Original URL,Tracking ID,Tracking URL,Error Notes\n" + "\n".join(
                f"{url(i)},default,{tracking(i)}," for i in (1, 0)
            )
            preview = await aliexpress.preview_capture_csv(capture["id"], aliexpress.PreviewCsvIn(
                text=text, version=capture["version"],
            ), self.user, session)
            self.assertEqual([row["affiliate_url"] for row in preview["items"]], [tracking(0), tracking(1)])
            saved = await aliexpress.get_capture(capture["id"], self.user, session)
            self.assertEqual(saved["version"], capture["version"])
            self.assertFalse(saved["items"][0].get("affiliate_url"))
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)
            for _ in range(2):
                result = await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(
                    name="CSV completo", text=text, version=preview["version"],
                ), self.user, session)
                self.assertEqual(result["status"], "completed")
                self.assertEqual([row["affiliate_url"] for row in result["items"]], [tracking(0), tracking(1)])
                self.assertIn(tracking(0), result["items"][0]["message"])
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 2)
            self.assertEqual(await session.scalar(select(func.count()).select_from(PublicationQueue)), 0)

    async def test_preview_and_confirmation_reject_stale_versions_and_other_users(self):
        async with self.sessions() as session:
            capture = await aliexpress.create_capture(payload(), self.user, session)
            text = f"{url(0)},{tracking(0)}"
            with self.assertRaises(HTTPException) as denied:
                await aliexpress.preview_capture_csv(capture["id"], aliexpress.PreviewCsvIn(text=text, version=1), self.other, session)
            self.assertEqual(denied.exception.status_code, 404)
            await aliexpress.edit_capture(capture["id"], aliexpress.CaptureUpdate(name="Changed", items=capture["items"], version=1), self.user, session)
            with self.assertRaises(HTTPException) as stale:
                await aliexpress.preview_capture_csv(capture["id"], aliexpress.PreviewCsvIn(text=text, version=1), self.user, session)
            self.assertEqual(stale.exception.status_code, 409)
            with self.assertRaises(HTTPException) as stale:
                await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(name="Changed", text=text, version=1), self.user, session)
            self.assertEqual(stale.exception.status_code, 409)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)

    async def test_csv_saved_without_price_then_completed_after_review(self):
        async with self.sessions() as session:
            data = payload(2)
            data.items[0].price = None
            capture = await aliexpress.create_capture(data, self.user, session)
            csv = "Original URL,Tracking URL\n" + "\n".join(f"{url(i)},{tracking(i)}" for i in (1, 0))
            pending = await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(name="Teste", text=csv), self.user, session)
            self.assertEqual(pending["status"], "pending_review")
            self.assertEqual(pending["missing_prices"], 1)
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 0)
            saved = await aliexpress.get_capture(capture["id"], self.user, session)
            self.assertIsNone(saved["selection_id"])
            self.assertEqual(saved["items"][0]["affiliate_url"], tracking(0))
            saved["items"][0]["price"] = "15.90"
            await aliexpress.edit_capture(capture["id"], aliexpress.CaptureUpdate(name="Teste", items=saved["items"], version=saved["version"]), self.user, session)
            result = await aliexpress.import_capture_csv(capture["id"], aliexpress.CaptureCsvIn(name="Teste"), self.user, session)
            self.assertEqual(result["status"], "completed")
            self.assertEqual(await session.scalar(select(func.count()).select_from(Offer)), 2)
            self.assertEqual(result["items"][0]["affiliate_url"], tracking(0))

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
