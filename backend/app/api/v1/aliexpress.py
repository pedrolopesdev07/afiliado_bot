from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.api.v1.mercado_livre import selection_out
from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    AffiliateSelectionItem,
    AliExpressCapture,
    ProductCandidate,
    User,
)
from app.db.session import get_session
from app.services.affiliate_batches import (
    owned_selection,
    process_batch,
    selection_items,
)
from app.services.aliexpress_captures import (
    CaptureFields,
    CaptureIn,
    CaptureUpdate,
    parse_products_csv,
    parse_returned_links,
)
from app.services.mercado_livre_captures import owned_capture, prepare_capture, save_capture

router = APIRouter(prefix="/aliexpress", tags=["AliExpress"])


def capture_out(capture):
    return {
        "id": capture.id,
        "name": capture.name,
        "source_url": capture.source_url,
        "items": capture.items,
        "version": capture.version,
        "selection_id": capture.selection_id,
        "created_at": capture.created_at,
    }


@router.get("/captures")
async def list_captures(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    rows = (
        await session.scalars(
            select(AliExpressCapture)
            .where(
                AliExpressCapture.user_id == user.id,
            )
            .order_by(AliExpressCapture.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {"id": row.id, "name": row.name, "count": len(row.items), "selection_id": row.selection_id}
        for row in rows
    ]


@router.post("/captures", status_code=201)
async def create_capture(
    data: CaptureIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    capture = await save_capture(session, user.id, data, model=AliExpressCapture)
    await session.commit()
    return capture_out(capture)


@router.get("/captures/{capture_id}")
async def get_capture(
    capture_id: UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    return capture_out(await owned_capture(session, capture_id, user.id, model=AliExpressCapture))


@router.put("/captures/{capture_id}")
async def edit_capture(
    capture_id: UUID,
    data: CaptureUpdate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    capture = await owned_capture(session, capture_id, user.id, lock=True, model=AliExpressCapture)
    if capture.selection_id or capture.version != data.version:
        raise HTTPException(
            409, "Este lote já foi preparado ou alterado em outra aba. Atualize a página."
        )
    capture.name = data.name
    previous = {row["product_url"]: row for row in capture.items}
    capture.items = [
        {**row.model_dump(mode="json"), "affiliate_error": previous.get(row.product_url, {}).get("affiliate_error")}
        for row in data.items
    ]
    capture.version += 1
    await session.commit()
    return capture_out(capture)


class VersionIn(BaseModel):
    version: int = Field(ge=1)


@router.delete("/captures/{capture_id}")
async def clear_capture(
    capture_id: UUID,
    data: VersionIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    capture = await owned_capture(session, capture_id, user.id, lock=True, model=AliExpressCapture)
    if capture.version != data.version:
        raise HTTPException(409, "Este lote foi alterado em outra aba. Atualize a página.")
    await session.delete(capture)
    await session.commit()
    return {"cleared": True}


@router.post("/captures/{capture_id}/prepare")
async def prepare_captured_batch(
    capture_id: UUID,
    data: VersionIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    selection_id = await prepare_capture(session, capture_id, user.id, data.version, model=AliExpressCapture, fields=CaptureFields, marketplace="aliexpress")
    await session.commit()
    return {"selection_id": selection_id}


class LinksIn(BaseModel):
    confirmed_order: bool = False
    text: str = Field(min_length=1, max_length=1_000_000)
    overwrite_candidate_ids: list[UUID] = Field(default_factory=list, max_length=150)


class CaptureCsvIn(LinksIn):
    name: str = Field(min_length=1, max_length=150)
    text: str = Field(default="", max_length=1_000_000)
    version: int | None = Field(default=None, ge=1)


class OriginalCsvIn(BaseModel):
    capture_key: UUID
    name: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=1_000_000)


@router.post("/csv-captures", status_code=201)
async def import_original_csv(
    data: OriginalCsvIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    items = parse_products_csv(data.text)
    capture = await save_capture(session, user.id, CaptureIn(
        capture_key=data.capture_key, name=data.name, source_url=items[0].product_url, items=items,
    ), model=AliExpressCapture)
    await session.commit()
    return capture_out(capture)


class PreviewCsvIn(LinksIn):
    version: int = Field(ge=1)


@router.post("/captures/{capture_id}/preview-csv")
async def preview_capture_csv(
    capture_id: UUID,
    data: PreviewCsvIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """Show associations before creating offers. This endpoint does not write."""
    capture = await owned_capture(session, capture_id, user.id, model=AliExpressCapture)
    if capture.selection_id or capture.version != data.version:
        raise HTTPException(409, "Esta importação foi alterada. Reabra e confira os produtos novamente.")
    errors = {}
    originals = [row["product_url"] for row in capture.items]
    links = parse_returned_links(data.text, originals, confirmed_order=data.confirmed_order, errors=errors)
    return {
        "version": capture.version,
        "items": [{**row, "affiliate_url": link, "affiliate_error": errors.get(row["product_url"])}
                  for row, link in zip(capture.items, links, strict=True)],
    }


@router.post("/captures/{capture_id}/import-csv")
async def import_capture_csv(
    capture_id: UUID,
    data: CaptureCsvIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create the immutable AliExpress batch only when its portal CSV arrives."""
    try:
        capture = await owned_capture(
            session, capture_id, user.id, lock=True, model=AliExpressCapture
        )
        if capture.selection_id:
            selection = await ali_selection(session, capture.selection_id, user.id)
            if selection.status == "completed":
                return await ali_out(session, selection)
        else:
            if data.version is not None and capture.version != data.version:
                raise HTTPException(409, "Os produtos mudaram após a revisão. Confira os vínculos novamente.")
            originals = [row["product_url"] for row in capture.items]
            csv_text = data.text or "\n".join(
                f'{row["product_url"]},{row.get("affiliate_url") or ""}'
                for row in capture.items
            )
            errors = {}
            links = parse_returned_links(csv_text, originals, confirmed_order=data.confirmed_order, errors=errors)
            if not data.text:
                errors.update({row["product_url"]: row["affiliate_error"] for row in capture.items if row.get("affiliate_error")})
            capture.items = [
                {**row, "affiliate_url": link, "affiliate_error": errors.get(row["product_url"])}
                for row, link in zip(capture.items, links, strict=True)
            ]
            capture.name = data.name.strip()
            capture.version += 1
            active_items = [row for row in capture.items if not row.get("excluded") and not row.get("affiliate_error") and row.get("affiliate_url")]
            if not active_items:
                await session.commit()
                return {"status": "no_valid_links", "capture_id": capture.id, "missing_prices": 0}
            missing = sum(row.get("price") is None for row in active_items)
            if missing:
                await session.commit()
                return {"status": "pending_review", "capture_id": capture.id, "missing_prices": missing}
            data.text = "\n".join(
                f'{row["product_url"]},{row["affiliate_url"]}' for row in active_items
            )
            # The CSV is the event that creates the batch. Keep the name chosen
            # for this import in both the capture and immutable selection.
            capture.name = data.name.strip()
            selection_id = await prepare_capture(
                session, capture_id, user.id, capture.version,
                model=AliExpressCapture, fields=CaptureFields, marketplace="aliexpress",
            )
            selection = await ali_selection(session, selection_id, user.id)
        batch = await session.scalar(
            select(AffiliateBatch).where(
                AffiliateBatch.selection_id == selection.id,
                AffiliateBatch.status != "completed",
            ).order_by(AffiliateBatch.number)
        )
        if not batch:
            raise HTTPException(409, "Esta captura já foi convertida em anúncios.")
        await process_batch(
            session, batch.id, user.id, data.text, data.overwrite_candidate_ids,
            marketplace="aliexpress", confirmed_order=data.confirmed_order,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return await ali_out(session, selection)


async def ali_selection(session, selection_id, user_id):
    selection = await owned_selection(session, selection_id, user_id)
    items = await selection_items(session, selection_id)
    if not items or any(item.snapshot.get("marketplace") != "aliexpress" for item in items):
        raise HTTPException(404, "Lote AliExpress não encontrado.")
    return selection


async def ali_out(session, selection):
    result = await selection_out(session, selection)
    captures = (await session.scalars(select(AliExpressCapture).where(
        AliExpressCapture.selection_id == selection.id, AliExpressCapture.user_id == selection.user_id,
    ))).all()
    result["import_errors"] = [
        {"product_url": row["product_url"], "title": row["title"], "error": row["affiliate_error"]}
        for capture in captures for row in capture.items if row.get("affiliate_error")
    ]
    result["max_links_per_batch"] = 150
    return result


@router.get("/selections")
async def selections(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(
        select(AffiliateSelection).where(
            AffiliateSelection.user_id == user.id,
            AffiliateSelection.id.in_(select(AffiliateSelectionItem.selection_id).join(
                ProductCandidate, ProductCandidate.id == AffiliateSelectionItem.candidate_id
            ).where(ProductCandidate.marketplace == "aliexpress")),
        ).order_by(AffiliateSelection.created_at.desc()).limit(100)
    )).all()
    return [{"id": row.id, "name": row.name, "status": row.status} for row in rows]


@router.get("/selections/{selection_id}")
async def get_selection(selection_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await ali_out(session, await ali_selection(session, selection_id, user.id))


@router.post("/batches/{batch_id}/copied")
async def mark_copied(batch_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    batch = await session.get(AffiliateBatch, batch_id)
    if not batch:
        raise HTTPException(404, "Lote não encontrado.")
    await ali_selection(session, batch.selection_id, user.id)
    await owned_selection(session, batch.selection_id, user.id, lock=True)
    await session.refresh(batch)
    if batch.status == "ready_to_copy":
        batch.status = "waiting_affiliate_links"
    await session.commit()
    return {"status": batch.status}


@router.post("/batches/{batch_id}/links")
async def receive_links(batch_id: UUID, data: LinksIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    try:
        batch = await session.get(AffiliateBatch, batch_id)
        if not batch:
            raise HTTPException(404, "Lote não encontrado.")
        selection = await ali_selection(session, batch.selection_id, user.id)
        await process_batch(session, batch_id, user.id, data.text, data.overwrite_candidate_ids, marketplace="aliexpress", confirmed_order=data.confirmed_order)
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return await ali_out(session, selection)
