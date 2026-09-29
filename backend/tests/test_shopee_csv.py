import csv
import io
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import test_whatsapp as fixtures
from fastapi import FastAPI
from sqlalchemy import func, select

from app.api.deps import current_user
from app.api.v1.automation import approve_candidate, reject_candidate, router
from app.api.v1.offer_workflow import ReviewEdit, edit_review
from app.db.base import (
    CandidateStatus,
    MiningRule,
    ProductCandidate,
    PublicationQueue,
    WhatsAppPublication,
)
from app.db.session import get_session
from app.schemas import CandidateApprove, CandidateReject
from app.services.automation import scan_rule
from app.services.marketplaces import ShopeeProvider
from app.services.shopee_csv import complete_pending, import_csv, parse_csv


@pytest.fixture(autouse=True)
def no_live_api(monkeypatch):
    monkeypatch.setattr(ShopeeProvider, "product_details", AsyncMock(return_value=({}, {})))

HEADER = ["Item Id", "Item Name", "Price", "Sales", "Nome da loja", "Commission Rate",
          "Commission", "Product Link", "Offer Link"]
ROW = ["42", 'Fone, edição "especial"', "28,99", "400mil+", "Loja", "19%", "R$5,51",
       "https://shopee.com.br/product/1/42", "https://s.shopee.com.br/abc"]


def content(rows=None, delimiter=",", encoding="utf-8-sig"):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=delimiter)
    writer.writerow(HEADER)
    writer.writerows(rows if rows is not None else [ROW])
    return stream.getvalue().encode(encoding)


@pytest.mark.parametrize("delimiter,encoding", [(",", "utf-8-sig"), (";", "cp1252")])
def test_csv_formats_and_values(delimiter, encoding):
    products, errors, total, duplicates = parse_csv(content(delimiter=delimiter, encoding=encoding))
    assert (errors, total, duplicates) == ([], 1, 0)
    product = products[0]
    assert product.title == ROW[1]
    assert product.price == Decimal("28.99")
    assert product.sales_count == 400000
    assert product.commission_rate == 19
    assert product.estimated_commission == Decimal("5.51")
    assert product.affiliate_url == ROW[-1]
    assert product.image_url == ""


def test_abbreviations_duplicates_and_partial_errors():
    abbreviated = ROW.copy()
    abbreviated[2:4] = ["1,6mil", "2mi+"]
    invalid = ROW.copy()
    invalid[7] = "https://shopee.com.br.evil.test/product/1/42"
    products, errors, total, duplicates = parse_csv(content([abbreviated, abbreviated, invalid]))
    assert (total, duplicates, len(errors)) == (3, 1, 1)
    assert products[0].price == 1600 and products[0].price_estimated
    assert products[0].sales_count == 2000000
    assert errors[0]["line"] == 4


@pytest.mark.parametrize("index,value", [(2, "NaN"), (2, "-1"), (2, "0"), (2, "1e500"),
    (5, "101%"), (7, "https://shopee.com.br/product/1/99"), (8, "javascript:alert(1)")])
def test_invalid_rows(index, value):
    row = ROW.copy()
    row[index] = value
    products, errors, _, _ = parse_csv(content([row]))
    assert not products and len(errors) == 1


@pytest.mark.parametrize("data", [b"", b"foo,bar\na,b", content([]), content([ROW] * 1001)],
                         ids=["empty", "header", "no-products", "limit"])
def test_invalid_files(data):
    with pytest.raises(ValueError):
        parse_csv(data)


class ImportTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.WorkflowTests.asyncSetUp
    asyncTearDown = fixtures.WorkflowTests.asyncTearDown

    async def test_enrichment_preserves_csv_link_and_generation(self):
        remote = parse_csv(content())[0][0]
        remote.image_url = "https://example.test/product.jpg"
        remote.price = Decimal("25.99")
        remote.rating = Decimal("4.8")
        remote.affiliate_url = "https://s.shopee.com.br/different"
        async with self.sessions() as session:
            generated = datetime.now(UTC) - timedelta(days=2)
            with patch.object(ShopeeProvider, "product_details", AsyncMock(return_value=({("1", "42"): remote}, {}))):
                result = await import_csv(session, self.user.id, content(), generated)
            candidate = await session.scalar(select(ProductCandidate))
            assert result["enriched"] == 1 and result["with_image"] == 1
            assert candidate.image_url == remote.image_url and candidate.rating == remote.rating
            assert candidate.current_price == remote.price and "25,99" in candidate.message_text
            assert candidate.affiliate_url == ROW[-1] and ROW[-1] in candidate.message_text
            assert candidate.affiliate_generated_at.replace(tzinfo=UTC) == generated
            assert candidate.status == CandidateStatus.pending_review

    async def test_complete_only_missing_fields_of_owned_pending_imports(self):
        async with self.sessions() as session:
            await import_csv(session, self.user.id, content(), datetime.now(UTC))
            item = await session.scalar(select(ProductCandidate))
            item.title = "Minha edição"
            item.current_price = 50
            item.message_text = "Meu anúncio"
            await session.commit()
            remote = parse_csv(content())[0][0]
            remote.image_url = "https://example.test/product.jpg"
            remote.rating = Decimal("4.8")
            with patch.object(ShopeeProvider, "product_details", AsyncMock(return_value=({("1", "42"): remote}, {}))):
                assert (await complete_pending(session, self.other.id))["updated"] == 0
                result = await complete_pending(session, self.user.id)
                await session.refresh(item)
                assert result["with_image"] == 1 and item.image_url == remote.image_url
                assert item.title == "Minha edição" and item.current_price == 50
                assert item.message_text == "Meu anúncio" and item.affiliate_url == ROW[-1]
                item.status = CandidateStatus.rejected
                item.image_url = ""
                await session.commit()
                assert (await complete_pending(session, self.user.id))["checked"] == 0

    async def test_only_approved_import_enters_selected_queue(self):
        async with self.sessions() as session:
            generated = datetime.now(UTC) - timedelta(days=1)
            await import_csv(session, self.user.id, content(), generated)
            candidate = await session.scalar(select(ProductCandidate))
            self.dest.selected = True
            session.add(self.dest)
            await session.commit()
            offer = await approve_candidate(candidate.id, CandidateApprove(
                send_now=False, destination_ids=[self.dest.id]), self.user, session)
            queue = await session.scalar(select(WhatsAppPublication))
            assert queue.status == "pending" and queue.destination_id == self.dest.id
            assert queue.candidate_id == candidate.id and queue.text == candidate.message_text
            assert offer.affiliate_generated_at.replace(tzinfo=UTC) == generated
            assert offer.product.image_url == ""
            assert candidate.status == CandidateStatus.queued
            other_row = ROW.copy()
            other_row[0] = "43"
            other_row[7] = "https://shopee.com.br/product/1/43"
            await import_csv(session, self.user.id, content([other_row]), generated)
            rejected = await session.scalar(select(ProductCandidate).where(ProductCandidate.external_id == "43"))
            await reject_candidate(rejected.id, CandidateReject(reason="Não quero publicar"), self.user, session)
            assert rejected.status == CandidateStatus.rejected
            assert await session.scalar(select(func.count()).select_from(WhatsAppPublication)) == 1

    async def test_mining_cannot_overwrite_or_auto_approve_import(self):
        async with self.sessions() as session:
            await import_csv(session, self.user.id, content(), datetime.now(UTC))
            candidate = await session.scalar(select(ProductCandidate))
            original_message = candidate.message_text
            product = parse_csv(content())[0][0]
            product.title = "Título da mineração"
            rule = MiningRule(user_id=self.user.id, name="Teste", marketplace="shopee",
                              filters={"delivery_mode": "direct", "category_mode": "all"})
            session.add(rule)
            await session.commit()
            provider = SimpleNamespace(search_offers=AsyncMock(return_value=[product]))
            with patch("app.services.automation.provider_for", return_value=provider):
                for status in [CandidateStatus.pending_review, CandidateStatus.rejected]:
                    candidate.status = status
                    await session.commit()
                    run = await scan_rule(session, rule, limit=1)
                    assert run.status.value == "completed", run.error_message
                    assert run.items_found == 1 and run.items_accepted == 0
                    await session.refresh(candidate)
                    assert candidate.status == status and candidate.title == ROW[1]
                    assert candidate.message_text == original_message

    async def test_import_reimport_edit_and_owner_isolation(self):
        generated = datetime.now(UTC) - timedelta(days=1)
        async with self.sessions() as session:
            result = await import_csv(session, self.user.id, content(), generated)
            assert result["imported"] == 1
            candidate = await session.scalar(select(ProductCandidate))
            assert candidate.status == CandidateStatus.pending_review
            assert ROW[-1] in candidate.message_text
            assert "28,99" in candidate.message_text
            edited = await edit_review(candidate.id, ReviewEdit(
                title="Nome editado", current_price=30, affiliate_url=ROW[-1],
                image_url="", message_text="Mensagem editada para revisão"), self.user, session)
            assert edited.image_url == ""
            for status in [CandidateStatus.pending_review, CandidateStatus.rejected, CandidateStatus.approved]:
                candidate.status = status
                await session.commit()
                result = await import_csv(session, self.user.id, content(), datetime.now(UTC))
                assert result["imported"] == 0 and result["duplicates"] == 1
                await session.refresh(candidate)
                assert candidate.title == "Nome editado" and candidate.status == status
                assert candidate.affiliate_generated_at.replace(tzinfo=UTC) == generated
            result = await import_csv(session, self.other.id, content(), generated)
            assert result["imported"] == 1
            for model in [PublicationQueue, WhatsAppPublication]:
                assert await session.scalar(select(func.count()).select_from(model)) == 0

    async def test_api_validation_and_upload(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[current_user] = lambda: self.user
        async with self.sessions() as session:
            async def database():
                yield session
            app.dependency_overrides[get_session] = database
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                url = "/marketplaces/shopee/import-csv"
                for date in [None, "2026-01-01T10:00", (datetime.now(UTC) + timedelta(days=1)).isoformat()]:
                    response = await client.post(url, params={"generated_at": date} if date else {}, content=content())
                    assert response.status_code == 422
                params = {"generated_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()}
                response = await client.post(url, params=params, content=content())
                assert response.status_code == 200 and response.json()["imported"] == 1
                response = await client.post(url, params=params, content=b"x" * (5 * 1024 * 1024 + 1))
                assert response.status_code == 413
