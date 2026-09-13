from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.db.base import (
    AffiliateBatch,
    AffiliateSelection,
    AffiliateSelectionItem,
    MercadoLivreCapture,
    Offer,
    ProductCandidate,
    User,
)
from app.db.session import get_session
from app.services.affiliate_batches import (
    MAX_LINKS_PER_BATCH,
    MAX_SELECTION_ITEMS,
    candidate_snapshot,
    freeze_selection,
    owned_selection,
    process_batch,
    selection_items,
)
from app.services.mercado_livre_captures import (
    CaptureIn,
    CaptureUpdate,
    owned_capture,
    prepare_capture,
    save_capture,
)

router = APIRouter(prefix="/mercado-livre", tags=["Mercado Livre"])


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
            select(MercadoLivreCapture)
            .where(
                MercadoLivreCapture.user_id == user.id,
            )
            .order_by(MercadoLivreCapture.created_at.desc())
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
    capture = await save_capture(session, user.id, data)
    await session.commit()
    return capture_out(capture)


@router.get("/captures/{capture_id}")
async def get_capture(
    capture_id: UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    return capture_out(await owned_capture(session, capture_id, user.id))


@router.put("/captures/{capture_id}")
async def edit_capture(
    capture_id: UUID,
    data: CaptureUpdate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    capture = await owned_capture(session, capture_id, user.id, lock=True)
    if capture.selection_id or capture.version != data.version:
        raise HTTPException(
            409, "Este lote já foi preparado ou alterado em outra aba. Atualize a página."
        )
    capture.name = data.name
    capture.items = [row.model_dump(mode="json") for row in data.items]
    capture.version += 1
    await session.commit()
    return capture_out(capture)


class SelectionIn(BaseModel):
    name: str = Field(default="Seleção Mercado Livre", min_length=1, max_length=150)


class SelectionItemsIn(BaseModel):
    version: int = Field(ge=1)
    candidate_ids: list[UUID] = Field(max_length=MAX_SELECTION_ITEMS)


class VersionIn(BaseModel):
    version: int = Field(ge=1)


@router.delete("/captures/{capture_id}")
async def clear_capture(
    capture_id: UUID,
    data: VersionIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    capture = await owned_capture(session, capture_id, user.id, lock=True)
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
    selection_id = await prepare_capture(session, capture_id, user.id, data.version)
    await session.commit()
    return {"selection_id": selection_id}


class LinksIn(BaseModel):
    text: str = Field(max_length=MAX_LINKS_PER_BATCH * 2050)
    overwrite_candidate_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_LINKS_PER_BATCH
    )


async def selection_out(session, selection):
    items = await selection_items(session, selection.id)
    batches = (
        await session.scalars(
            select(AffiliateBatch)
            .where(AffiliateBatch.selection_id == selection.id)
            .order_by(AffiliateBatch.number)
        )
    ).all()
    offers = {
        offer.id: offer
        for offer in (
            await session.scalars(
                select(Offer).where(
                    Offer.id.in_([item.offer_id for item in items if item.offer_id]),
                    Offer.user_id == selection.user_id,
                )
            )
        ).all()
    }
    return {
        "id": selection.id,
        "name": selection.name,
        "status": selection.status,
        "version": selection.version,
        "max_links_per_batch": MAX_LINKS_PER_BATCH,
        "max_selection_items": MAX_SELECTION_ITEMS,
        "items": [
            {
                "id": item.id,
                "candidate_id": item.candidate_id,
                "sequence": item.sequence,
                "snapshot": item.snapshot,
                "batch_id": item.batch_id,
                "batch_position": item.batch_position,
                "affiliate_url": item.affiliate_url,
                "offer_id": item.offer_id,
                "message": (
                    offers[item.offer_id].edited_text or offers[item.offer_id].generated_text
                )
                if item.offer_id in offers
                else None,
            }
            for item in items
        ],
        "batches": [
            {
                "id": batch.id,
                "number": batch.number,
                "status": batch.status,
                "urls": "\n".join(
                    item.snapshot["product_url"] for item in items if item.batch_id == batch.id
                ),
                "completed_at": batch.completed_at,
            }
            for batch in batches
        ],
    }


@router.get("/selections")
async def selections(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    rows = (
        await session.scalars(
            select(AffiliateSelection)
            .where(AffiliateSelection.user_id == user.id, ~AffiliateSelection.id.in_(
                select(AffiliateSelectionItem.selection_id).join(ProductCandidate, ProductCandidate.id == AffiliateSelectionItem.candidate_id).where(ProductCandidate.marketplace == "aliexpress")
            ))
            .order_by(AffiliateSelection.created_at.desc())
            .limit(100)
        )
    ).all()
    return [{"id": row.id, "name": row.name, "status": row.status} for row in rows]


@router.post("/selections", status_code=201)
async def create_selection(
    data: SelectionIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    row = AffiliateSelection(user_id=user.id, name=data.name)
    session.add(row)
    await session.commit()
    return await selection_out(session, row)


@router.get("/selections/{selection_id}")
async def get_selection(
    selection_id: UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    return await selection_out(session, await owned_selection(session, selection_id, user.id))


@router.put("/selections/{selection_id}/items")
async def update_items(
    selection_id: UUID,
    data: SelectionItemsIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    selection = await owned_selection(session, selection_id, user.id, lock=True)
    if selection.status != "draft" or selection.version != data.version:
        raise HTTPException(409, "A seleção foi alterada ou já possui lotes. Atualize a página.")
    if len(set(data.candidate_ids)) != len(data.candidate_ids):
        raise HTTPException(422, "Não repita produtos na seleção.")
    candidates = (
        await session.scalars(
            select(ProductCandidate).where(
                ProductCandidate.id.in_(data.candidate_ids),
                ProductCandidate.user_id == user.id,
                ProductCandidate.marketplace == "mercado_livre",
            )
        )
    ).all()
    by_id = {
        item.id: item for item in candidates if (item.discovery_metadata or {}).get("official_item")
    }
    if len(by_id) != len(data.candidate_ids):
        raise HTTPException(
            422, "Selecione apenas anúncios consultados pela API oficial nesta conta."
        )
    snapshots = [candidate_snapshot(by_id[identity]) for identity in data.candidate_ids]
    await session.execute(
        delete(AffiliateSelectionItem).where(AffiliateSelectionItem.selection_id == selection.id)
    )
    for sequence, (identity, snapshot) in enumerate(
        zip(data.candidate_ids, snapshots, strict=True), start=1
    ):
        session.add(
            AffiliateSelectionItem(
                selection_id=selection.id,
                candidate_id=identity,
                sequence=sequence,
                snapshot=snapshot,
            )
        )
    selection.version += 1
    await session.commit()
    return await selection_out(session, selection)


@router.post("/selections/{selection_id}/batches")
async def generate_batches(
    selection_id: UUID,
    data: VersionIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    selection = await owned_selection(session, selection_id, user.id, lock=True)
    await freeze_selection(session, selection, data.version)
    await session.commit()
    return await selection_out(session, selection)


@router.post("/batches/{batch_id}/copied")
async def mark_copied(
    batch_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    batch = await session.scalar(
        select(AffiliateBatch)
        .join(AffiliateSelection)
        .where(AffiliateBatch.id == batch_id, AffiliateSelection.user_id == user.id)
    )
    if not batch:
        raise HTTPException(404, "Lote não encontrado.")
    await owned_selection(session, batch.selection_id, user.id, lock=True)
    await session.refresh(batch)
    if batch.status == "ready_to_copy":
        batch.status = "waiting_affiliate_links"
    await session.commit()
    return {"status": batch.status}


@router.post("/batches/{batch_id}/links")
async def receive_links(
    batch_id: UUID,
    data: LinksIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        batch = await process_batch(
            session, batch_id, user.id, data.text, data.overwrite_candidate_ids
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return await selection_out(session, await owned_selection(session, batch.selection_id, user.id))
