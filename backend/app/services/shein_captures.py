"""Validate browser captures and import SHEIN products into the existing review queue."""

import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from app.db.base import CandidateStatus, ProductCandidate, User
from app.services.affiliate_lifetime import AffiliateGeneratedAt
from app.services.automation import message_for
from app.services.copy import shein_promotion_copy
from app.services.marketplaces import NormalizedProduct


def shein_url(value: str) -> str:
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower()
        if (
            url.scheme != "https"
            or not (host == "shein.com" or host.endswith(".shein.com"))
            or url.username
            or url.password
            or url.port not in (None, 443)
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            raise ValueError
    except ValueError as exc:
        raise ValueError("Use uma URL HTTPS da SHEIN.") from exc
    return value


class SheinProduct(BaseModel):
    product_url: str = Field(max_length=2048)
    title: str = Field(min_length=3, max_length=500)
    image_url: str = Field(default="", max_length=2048)
    price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    original_price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    original_price_estimated: bool = False
    discount_percentage: int = Field(default=0, ge=0, le=100)
    sales_count: int | None = Field(default=None, ge=0)
    national_shipping: bool = False
    is_promotion: bool = False
    category_name: str = Field(default="", max_length=150)
    currency: str = Field(default="BRL", pattern="^BRL$")
    affiliate_url: str | None = Field(default=None, max_length=2048)
    affiliate_generated_at: AffiliateGeneratedAt | None = None
    share_text: str | None = Field(default=None, max_length=20000)

    @field_validator("affiliate_url")
    @classmethod
    def affiliate_link(cls, value):
        return shein_url(value) if value else None

    @field_validator("product_url")
    @classmethod
    def product_link(cls, value):
        path = urlsplit(shein_url(value)).path
        if not re.search(r"-p-\d+\.html$", path):
            raise ValueError("Use o link completo do produto SHEIN (-p-ID.html).")
        return f"https://br.shein.com{path}"

    @field_validator("image_url")
    @classmethod
    def image_link(cls, value):
        if not value:
            return value
        url = urlsplit(value)
        host = (url.hostname or "").lower()
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.port not in (None, 443)
            or any(char.isspace() or ord(char) < 32 for char in value)
            or not any(
                host == domain or host.endswith("." + domain)
                for domain in ("shein.com", "ltwebstatic.com")
            )
        ):
            raise ValueError("Use uma imagem HTTPS da SHEIN.")
        return value

    @model_validator(mode="after")
    def check_prices(self):
        if self.original_price is None or self.original_price_estimated:
            self.original_price = None
            self.original_price_estimated = False
            if 0 < self.discount_percentage < 100:
                estimated = (self.price * 100 / (100 - self.discount_percentage)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if self.price < estimated <= Decimal("9999999999.99"):
                    self.original_price = estimated
                    self.original_price_estimated = True
        if self.original_price is not None and self.original_price <= self.price:
            raise ValueError("O preço original deve ser maior que o preço atual.")
        if self.affiliate_url:
            returned_id = re.search(r"-p-(\d+)\.html$", urlsplit(self.affiliate_url).path)
            product_id = re.search(r"-p-(\d+)\.html$", urlsplit(self.product_url).path)
            if returned_id and returned_id[1] != product_id[1]:
                raise ValueError(
                    "O link afiliado corresponde a outro produto. Confira a ordem do lote."
                )
        if self.share_text and (
            not self.affiliate_url or self.affiliate_url not in self.share_text
        ):
            raise ValueError("A mensagem do Ganhe deve conter o link afiliado informado.")
        return self


class SheinCapture(BaseModel):
    source_url: str = Field(max_length=4096)
    items: list[SheinProduct] = Field(min_length=1, max_length=100)

    @field_validator("source_url")
    @classmethod
    def source_link(cls, value):
        return shein_url(value)

    @model_validator(mode="after")
    def unique_products(self):
        identities = [
            re.search(r"-p-(\d+)\.html$", urlsplit(item.product_url).path)[1] for item in self.items
        ]
        if len(set(identities)) != len(identities):
            raise ValueError("A captura contém produtos repetidos.")
        return self


async def import_capture(session, user_id, capture: SheinCapture):
    # Serialize imports per user to make retries and concurrent tabs idempotent.
    await session.scalar(select(User).where(User.id == user_id).with_for_update())
    imported = skipped = updated = 0
    for item in capture.items:
        identity = re.search(r"-p-(\d+)\.html$", urlsplit(item.product_url).path)[1]
        candidate = await session.scalar(
            select(ProductCandidate)
            .where(
                ProductCandidate.user_id == user_id,
                ProductCandidate.marketplace == "shein",
                ProductCandidate.external_id == identity,
            )
            .with_for_update()
        )
        if candidate:
            if item.affiliate_url and candidate.status == CandidateStatus.pending_review:
                previous_link = candidate.affiliate_url or candidate.product_url
                previous_message = candidate.message_text
                candidate.affiliate_url = item.affiliate_url
                candidate.affiliate_generated_at = item.affiliate_generated_at
                candidate.affiliate_registered_at = datetime.now(UTC)
                if item.share_text:
                    candidate.discovery_metadata = {
                        **(candidate.discovery_metadata or {}),
                        "shein_share_text": item.share_text,
                    }
                candidate.message_text = (
                    previous_message.replace(previous_link, item.affiliate_url)
                    if previous_message and previous_link in previous_message
                    else message_for(
                        NormalizedProduct(
                            marketplace="shein",
                            external_id=identity,
                            title=candidate.title,
                            product_url=candidate.product_url,
                            image_url=candidate.image_url,
                            price=candidate.current_price,
                            original_price=candidate.original_price,
                            discount_percentage=candidate.discount_percentage,
                            category_name=candidate.category_name,
                        ),
                        item.affiliate_url,
                    )
                )
                updated += 1
                continue
            skipped += 1
            continue
        discount = item.discount_percentage
        if item.original_price and not item.original_price_estimated:
            discount = int((item.original_price - item.price) * 100 / item.original_price)
        product = NormalizedProduct(
            marketplace="shein",
            external_id=identity,
            title=item.title,
            product_url=item.product_url,
            image_url=item.image_url,
            price=item.price,
            original_price=item.original_price,
            discount_percentage=discount,
            sales_count=item.sales_count,
            category_name=item.category_name or None,
            affiliate_url=item.affiliate_url,
        )
        share_message = item.share_text
        if share_message and item.original_price_estimated:
            reference = f"{item.original_price:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
            share_message = f"De: R$ {reference} (estimado)\n{share_message}"
        if share_message:
            share_message = shein_promotion_copy(share_message, discount)
        candidate = ProductCandidate(
            user_id=user_id,
            marketplace="shein",
            external_id=identity,
            title=item.title,
            product_url=item.product_url,
            image_url=item.image_url,
            current_price=item.price,
            original_price=item.original_price,
            discount_percentage=discount,
            sales_count=item.sales_count,
            category_name=item.category_name or None,
            status=CandidateStatus.pending_review,
            offer_score=min(100, discount * 2),
            last_seen_at=datetime.now(UTC),
            discovery_metadata={
                "source": "shein_extension",
                "source_url": capture.source_url,
                "national_shipping": item.national_shipping,
                "is_promotion": item.is_promotion or discount > 0,
                "shein_share_text": item.share_text,
                "original_price_estimated": item.original_price_estimated,
            },
            affiliate_url=item.affiliate_url,
            affiliate_generated_at=item.affiliate_generated_at,
            affiliate_registered_at=datetime.now(UTC) if item.affiliate_url else None,
            message_text=share_message
            if share_message and len(share_message) <= 1024
            else message_for(product, item.affiliate_url),
        )
        session.add(candidate)
        imported += 1
    await session.commit()
    result = {"imported": imported, "skipped": skipped}
    if updated:
        result["updated"] = updated
    return result
