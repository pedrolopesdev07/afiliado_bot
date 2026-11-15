from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.db.base import (
    LinkImportBatch,
    LinkImportItem,
    Offer,
    OfferStatus,
    Product,
    PublicationQueue,
    QueueStatus,
    TelegramDestination,
    User,
)
from app.db.session import get_session
from app.services.affiliate_batches import validate_link
from app.services.automation import process_publication_queue
from app.services.commissions import apply_offer_commission
from app.services.copy import CopyGenerator
from app.services.product_import import ProductImporter, ProductImportError

router = APIRouter(prefix="/link-imports", tags=["Links em lote"])
importer = ProductImporter()


class BatchIn(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=103000)


class SettingsIn(BaseModel):
    enabled: bool = False
    minimum_interval_minutes: int = Field(default=15, ge=1, le=1440)
    maximum_interval_minutes: int = Field(default=15, ge=1, le=1440)
    hourly_limit: int = Field(default=4, ge=1, le=60)
    run_all_day: bool = True
    allowed_start_minute: int = Field(default=480, ge=0, le=1439)
    allowed_end_minute: int = Field(default=1320, ge=0, le=1439)

    @model_validator(mode="after")
    def valid_window(self):
        if self.maximum_interval_minutes < self.minimum_interval_minutes:
            raise ValueError("O intervalo máximo deve ser maior ou igual ao mínimo.")
        if not self.run_all_day and self.allowed_start_minute == self.allowed_end_minute:
            raise ValueError("Informe horários de início e fim diferentes.")
        return self


class EnqueueIn(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=50)
    destination_ids: list[UUID] = Field(min_length=1, max_length=10)
    send_now: bool = False


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1024)


async def owned_batch(session, batch_id, user_id, lock=False):
    query = select(LinkImportBatch).where(
        LinkImportBatch.id == batch_id,
        LinkImportBatch.user_id == user_id,
    )
    batch = await session.scalar(query.with_for_update() if lock else query)
    if batch is None:
        raise HTTPException(404, "Lote não encontrado.")
    return batch


async def owned_item(session, batch_id, item_id):
    item = await session.scalar(
        select(LinkImportItem)
        .where(
            LinkImportItem.id == item_id,
            LinkImportItem.batch_id == batch_id,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Link não encontrado neste lote.")
    return item


async def batch_out(session, batch):
    rows = (
        await session.execute(
            select(LinkImportItem, Offer, Product)
            .outerjoin(Offer, Offer.id == LinkImportItem.offer_id)
            .outerjoin(Product, Product.id == Offer.product_id)
            .where(LinkImportItem.batch_id == batch.id)
            .order_by(LinkImportItem.sequence)
        )
    ).all()
    queues = (
        await session.scalars(
            select(PublicationQueue)
            .where(
                PublicationQueue.link_batch_id == batch.id,
            )
            .order_by(PublicationQueue.created_at)
        )
    ).all()
    return {
        "id": batch.id,
        "name": batch.name,
        "settings": {key: getattr(batch, key) for key in SettingsIn.model_fields},
        "items": [
            {
                "id": item.id,
                "url": item.url,
                "error": item.error,
                "offer_id": item.offer_id,
                "title": product.title if product else None,
                "image_url": product.image_url if product else None,
                "price": offer.price_snapshot if offer else None,
                "message": (offer.edited_text or offer.generated_text) if offer else "",
                "queue": [
                    {
                        "id": q.id,
                        "destination_id": q.destination_id,
                        "status": q.status,
                        "error": q.last_error,
                        "available_at": q.available_at,
                    }
                    for q in queues
                    if q.offer_id == item.offer_id
                ],
            }
            for item, offer, product in rows
        ],
    }


@router.get("")
async def list_batches(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    rows = (
        await session.scalars(
            select(LinkImportBatch)
            .where(
                LinkImportBatch.user_id == user.id,
            )
            .order_by(LinkImportBatch.created_at.desc())
            .limit(100)
        )
    ).all()
    return [{"id": row.id, "name": row.name, "enabled": row.enabled} for row in rows]


@router.post("", status_code=201)
async def create_batch(
    data: BatchIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    links = list(
        dict.fromkeys(validate_link(line) for line in data.text.splitlines() if line.strip())
    )
    if not links or len(links) > 50:
        raise HTTPException(422, "Cole de 1 a 50 links, um por linha.")
    if not data.name.strip():
        raise HTTPException(422, "Informe um nome para o lote.")
    existing = await session.get(LinkImportBatch, data.id)
    if existing:
        batch = await owned_batch(session, data.id, user.id)
        previous = (
            await session.scalars(
                select(LinkImportItem.url)
                .where(
                    LinkImportItem.batch_id == batch.id,
                )
                .order_by(LinkImportItem.sequence)
            )
        ).all()
        if list(previous) != links or batch.name != data.name.strip():
            raise HTTPException(409, "Este lote já foi criado com outros dados. Crie um novo lote.")
        return await batch_out(session, batch)
    batch = LinkImportBatch(id=data.id, user_id=user.id, name=data.name.strip())
    session.add(batch)
    await session.flush()
    session.add_all(
        [LinkImportItem(batch_id=batch.id, url=url, sequence=i) for i, url in enumerate(links)]
    )
    await session.commit()
    return await batch_out(session, batch)


@router.get("/{batch_id}")
async def get_batch(
    batch_id: UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    return await batch_out(session, await owned_batch(session, batch_id, user.id))


@router.post("/{batch_id}/items/{item_id}/import")
async def import_item(
    batch_id: UUID,
    item_id: UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    batch = await owned_batch(session, batch_id, user.id)
    item = await owned_item(session, batch_id, item_id)
    if not item.offer_id:
        try:
            imported = await importer.import_url(item.url)
            if imported.marketplace != "mercado_livre":
                raise ProductImportError("O link não corresponde a um produto do Mercado Livre.")
        except ProductImportError as exc:
            item.error = str(exc)
        else:
            product = await session.scalar(
                select(Product).where(
                    Product.marketplace == imported.marketplace,
                    Product.external_id == imported.external_id,
                )
            )
            if product is None:
                product = Product(**imported.__dict__, product_metadata={})
                session.add(product)
            else:
                for key, value in imported.__dict__.items():
                    setattr(product, key, value)
            await session.flush()
            offer = Offer(
                user_id=user.id,
                product_id=product.id,
                affiliate_url=item.url,
                price_snapshot=product.price,
                original_price_snapshot=product.original_price,
                discount_snapshot=product.discount_percentage,
                generated_text=CopyGenerator().generate(product, item.url, None),
                status=OfferStatus.ready,
            )
            session.add(offer)
            await apply_offer_commission(session, offer, product)
            await session.flush()
            item.offer_id, item.error = offer.id, None
        await session.commit()
    return await batch_out(session, batch)


@router.patch("/{batch_id}/settings")
async def save_settings(
    batch_id: UUID,
    data: SettingsIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    batch = await owned_batch(session, batch_id, user.id, lock=True)
    for key, value in data.model_dump().items():
        setattr(batch, key, value)
    await session.commit()
    return await batch_out(session, batch)


@router.patch("/{batch_id}/items/{item_id}")
async def edit_message(
    batch_id: UUID,
    item_id: UUID,
    data: MessageIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    batch = await owned_batch(session, batch_id, user.id, lock=True)
    item = await owned_item(session, batch_id, item_id)
    queues = (
        await session.scalars(
            select(PublicationQueue)
            .where(
                PublicationQueue.link_batch_id == batch.id,
                PublicationQueue.offer_id == item.offer_id,
            )
            .with_for_update()
        )
    ).all()
    if any(q.status in (QueueStatus.processing, QueueStatus.completed) for q in queues) or (
        batch.enabled and queues
    ):
        raise HTTPException(
            409, "Pause a fila antes de editar. Mensagens já enviadas não podem ser alteradas aqui."
        )
    offer = await session.get(Offer, item.offer_id) if item.offer_id else None
    if not offer or not data.text.strip():
        raise HTTPException(422, "Gere uma mensagem válida antes de salvar.")
    offer.edited_text = data.text.strip()
    await session.commit()
    return await batch_out(session, batch)


@router.post("/{batch_id}/enqueue")
async def enqueue(
    batch_id: UUID,
    data: EnqueueIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    batch = await owned_batch(session, batch_id, user.id, lock=True)
    ids, dest_ids = set(data.item_ids), set(data.destination_ids)
    items = (
        await session.scalars(
            select(LinkImportItem)
            .where(
                LinkImportItem.batch_id == batch.id,
                LinkImportItem.id.in_(ids),
            )
            .order_by(LinkImportItem.sequence)
        )
    ).all()
    destinations = (
        await session.scalars(
            select(TelegramDestination).where(
                TelegramDestination.user_id == user.id,
                TelegramDestination.id.in_(dest_ids),
                TelegramDestination.active.is_(True),
                TelegramDestination.bot_can_post.is_(True),
            )
        )
    ).all()
    if len(items) != len(ids) or any(not item.offer_id for item in items):
        raise HTTPException(422, "Selecione apenas mensagens geradas neste lote.")
    if len(destinations) != len(dest_ids):
        raise HTTPException(422, "Selecione destinos válidos com permissão para publicar.")
    queue_ids = []
    for item in items:
        for dest in destinations:
            key = f"link:{item.id}:{dest.id}"
            queue = await session.scalar(
                select(PublicationQueue)
                .where(
                    PublicationQueue.idempotency_key == key,
                )
                .with_for_update()
            )
            if queue is None:
                queue = PublicationQueue(
                    user_id=user.id,
                    link_batch_id=batch.id,
                    offer_id=item.offer_id,
                    bot_id=dest.bot_id,
                    destination_id=dest.id,
                    idempotency_key=key,
                    available_at=datetime.now(UTC),
                    status=QueueStatus.pending,
                )
                session.add(queue)
                await session.flush()
            elif queue.status in (QueueStatus.failed, QueueStatus.cancelled):
                queue.status, queue.attempts, queue.last_error = QueueStatus.pending, 0, None
                queue.available_at = datetime.now(UTC)
            if queue.status == QueueStatus.pending:
                if data.send_now:
                    queue.available_at = datetime.now(UTC)
                queue_ids.append(queue.id)
    await session.commit()
    sent = 0
    if data.send_now:
        for offset in range(0, len(queue_ids), 50):
            sent += await process_publication_queue(
                session,
                user_id=user.id,
                link_batch_id=batch.id,
                queue_ids=queue_ids[offset : offset + 50],
                force=True,
                limit=50,
            )
    return {"batch": await batch_out(session, batch), "sent": sent}


@router.post("/{batch_id}/items/{item_id}/cancel")
async def cancel_item(
    batch_id: UUID,
    item_id: UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    batch = await owned_batch(session, batch_id, user.id, lock=True)
    item = await owned_item(session, batch_id, item_id)
    queues = (
        await session.scalars(
            select(PublicationQueue)
            .where(
                PublicationQueue.link_batch_id == batch.id,
                PublicationQueue.offer_id == item.offer_id,
                PublicationQueue.status.in_([QueueStatus.pending, QueueStatus.failed]),
            )
            .with_for_update()
        )
    ).all()
    for queue in queues:
        queue.status = QueueStatus.cancelled
    await session.commit()
    return await batch_out(session, batch)
