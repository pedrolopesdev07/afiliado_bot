"""User-reviewed browser captures. No outbound marketplace requests."""

import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    AffiliateSelectionItem,
    CandidateStatus,
    MercadoLivreCapture,
    ProductCandidate,
)
from app.services.affiliate_batches import MAX_LINKS_PER_BATCH, candidate_snapshot


def mercado_url(value: str) -> str:
    url = urlsplit(value.strip())
    host = (url.hostname or "").lower()
    if (
        url.scheme != "https"
        or url.username
        or url.password
        or url.port not in (None, 443)
        or not (host == "mercadolivre.com.br" or host.endswith(".mercadolivre.com.br"))
        or any(c.isspace() or ord(c) < 32 for c in value)
    ):
        raise ValueError("Use uma URL HTTPS do Mercado Livre Brasil.")
    return urlunsplit(("https", host, url.path, url.query, ""))


def product_identity(value: str) -> tuple[str, str]:
    value = mercado_url(value)
    url = urlsplit(value)
    catalog = re.search(r"/p/(MLB[0-9]+)(?:/|$)", url.path, re.I)
    if catalog:
        wid = parse_qs(url.query).get("wid", [""])[0].upper()
        identity = wid if re.fullmatch(r"MLB[0-9]+", wid) else f"catalog:{catalog[1].upper()}"
        return identity, urlunsplit(
            (
                "https",
                url.hostname,
                url.path,
                urlencode({"wid": wid}) if identity == wid else "",
                "",
            )
        )
    item = re.search(r"(?:^|/)MLB-?([0-9]+)(?:[-/]|$)", url.path, re.I)
    if not item:
        raise ValueError(
            "O link deve identificar um anúncio ou produto de catálogo do Mercado Livre."
        )
    return f"MLB{item[1]}", urlunsplit(("https", url.hostname, url.path, "", ""))


class CapturedProduct(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    product_url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=500)
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    image_url: str = Field(default="", max_length=2048)

    @field_validator("product_url")
    @classmethod
    def product_link(cls, value):
        return product_identity(value)[1]

    @field_validator("image_url")
    @classmethod
    def image_link(cls, value):
        if not value:
            return ""
        url = urlsplit(value)
        host = (url.hostname or "").lower()
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.port not in (None, 443)
            or not (host == "mlstatic.com" or host.endswith(".mlstatic.com"))
        ):
            raise ValueError("Use uma imagem HTTPS do domínio mlstatic.com.")
        return value


class CaptureFields(BaseModel):
    identity: ClassVar[Callable] = staticmethod(product_identity)
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    items: list[CapturedProduct] = Field(min_length=1, max_length=MAX_LINKS_PER_BATCH)

    @model_validator(mode="after")
    def unique_products(self):
        identities = [self.identity(row.product_url)[0] for row in self.items]
        if len(set(identities)) != len(identities):
            raise ValueError("Há produtos repetidos no lote. Remova as duplicatas.")
        return self


class CaptureIn(CaptureFields):
    capture_key: UUID
    source_url: str = Field(min_length=1, max_length=2048)

    @field_validator("source_url")
    @classmethod
    def source_link(cls, value):
        return mercado_url(value)


class CaptureUpdate(CaptureFields):
    version: int = Field(ge=1)


async def owned_capture(session, capture_id, user_id, *, lock=False, model=MercadoLivreCapture):
    query = select(model).where(
        model.id == capture_id,
        model.user_id == user_id,
    )
    if lock:
        query = query.with_for_update()
    capture = await session.scalar(query)
    if not capture:
        raise HTTPException(404, "Captura não encontrada.")
    return capture


async def save_capture(session, user_id, data: CaptureIn, *, model=MercadoLivreCapture):
    digest = hashlib.sha256(
        json.dumps(data.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    await session.execute(
        insert(model)
        .values(
            user_id=user_id,
            capture_key=data.capture_key,
            input_digest=digest,
            name=data.name,
            source_url=data.source_url,
            items=[row.model_dump(mode="json") for row in data.items],
            version=1,
        )
        .on_conflict_do_nothing(
            index_elements=[model.user_id, model.capture_key]
        )
    )
    capture = await session.scalar(
        select(model).where(
            model.user_id == user_id,
            model.capture_key == data.capture_key,
        )
    )
    if capture.input_digest != digest:
        raise HTTPException(
            409, "Esta captura já foi salva com outros dados. Abra o lote salvo para editar."
        )
    return capture


async def prepare_capture(session, capture_id, user_id, version, *, model=MercadoLivreCapture, fields=CaptureFields, marketplace="mercado_livre"):
    capture = await owned_capture(session, capture_id, user_id, lock=True, model=model)
    if capture.selection_id:
        return capture.selection_id
    if capture.version != version:
        raise HTTPException(409, "O lote foi alterado em outra aba. Atualize a página.")
    data = fields(name=capture.name, items=capture.items)
    if marketplace == "aliexpress":
        data.items = [row for row in data.items if not row.excluded and not row.affiliate_error]
        if not data.items:
            raise HTTPException(422, "Mantenha pelo menos um produto no lote.")
    identity_for = fields.identity
    if any(row.price is None for row in data.items):
        raise HTTPException(
            422, "Complete e confira o preço de todos os produtos antes de preparar as ofertas."
        )
    selection = AffiliateSelection(user_id=user_id, name=capture.name, status="batched", version=1)
    session.add(selection)
    await session.flush()
    batch = AffiliateBatch(selection_id=selection.id, number=1, status="ready_to_copy")
    session.add(batch)
    await session.flush()
    # Preserve already-reviewed candidate state and API facts; the new immutable snapshot
    # uses this capture's values even when the product exists from an earlier search.
    candidates = {}
    now = datetime.now(UTC)
    for row in sorted(data.items, key=lambda item: identity_for(item.product_url)[0]):
        identity = identity_for(row.product_url)[0]
        metadata = {
            "source": "browser_extension",
            "official_item": False,
            "price_confirmed": False,
            "reviewed_in_capture": True,
            "collected_at": capture.created_at.isoformat(),
            "source_url": capture.source_url,
            "capture_id": str(capture.id),
            "currency_id": "BRL",
        }
        values = dict(
            user_id=user_id,
            marketplace=marketplace,
            external_id=identity,
            title=row.title,
            product_url=row.product_url,
            image_url=row.image_url,
            current_price=row.price,
            original_price=None,
            discount_percentage=None,
            discovery_metadata=metadata,
            last_seen_at=now,
            status=CandidateStatus.pending_review,
        )
        await session.execute(
            insert(ProductCandidate)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=[
                    ProductCandidate.user_id,
                    ProductCandidate.marketplace,
                    ProductCandidate.external_id,
                ],
            )
        )
        candidate = await session.scalar(
            select(ProductCandidate).where(
                ProductCandidate.user_id == user_id,
                ProductCandidate.marketplace == marketplace,
                ProductCandidate.external_id == identity,
            )
        )
        # No need to overwrite a shared candidate to create a snapshot of the reviewed capture.
        snapshot = candidate_snapshot(ProductCandidate(**values), marketplace=marketplace)
        candidates[identity] = (candidate.id, snapshot)
    for index, row in enumerate(data.items, 1):
        candidate_id, snapshot = candidates[identity_for(row.product_url)[0]]
        session.add(
            AffiliateSelectionItem(
                selection_id=selection.id,
                candidate_id=candidate_id,
                sequence=index,
                snapshot=snapshot,
                batch_id=batch.id,
                batch_position=index,
            )
        )
    capture.selection_id = selection.id
    capture.version += 1
    await session.flush()
    return selection.id
