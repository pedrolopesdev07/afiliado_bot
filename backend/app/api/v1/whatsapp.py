from datetime import UTC, datetime, timedelta
from secrets import compare_digest
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.api.deps import current_user
from app.core.config import get_settings
from app.db.base import (
    Offer,
    Product,
    User,
    WhatsAppAccount,
    WhatsAppDestination,
    WhatsAppEvent,
    WhatsAppPublication,
)
from app.db.session import get_session
from app.services.affiliate_lifetime import require_valid_link
from app.services.infrastructure import welcomes_allowed
from app.services.queue_diagnostics import aware
from app.services.whatsapp import account_stats, bridge, eligibility, send_now, sync_connection

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp"])


class MemberJoinedIn(BaseModel):
    account_id: UUID
    group_id: str = Field(pattern=r"^[0-9-]+@g\.us$", max_length=100)
    event_id: UUID


@router.get("/internal/welcome-groups/{account_id}")
async def welcome_groups(account_id: UUID, authorization: str = Header(default=""),
                         session=Depends(get_session)):
    token = get_settings().whatsapp_bridge_token
    if not token or not compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "Nao autorizado.")
    if not await welcomes_allowed(session):
        return {"group_ids": []}
    groups = (await session.scalars(select(WhatsAppDestination.group_id).join(
        WhatsAppAccount, WhatsAppAccount.id == WhatsAppDestination.account_id
    ).where(
        WhatsAppDestination.account_id == account_id,
        WhatsAppDestination.user_id == WhatsAppAccount.user_id,
        WhatsAppDestination.active.is_(True),
        WhatsAppDestination.selected.is_(True),
        WhatsAppAccount.enabled.is_(True),
    ))).all()
    return {"group_ids": list(groups)}


@router.post("/internal/member-joined")
async def member_joined(data: MemberJoinedIn, authorization: str = Header(default=""),
                        session=Depends(get_session)):
    token = get_settings().whatsapp_bridge_token
    if not token or not compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "Não autorizado.")
    if not await welcomes_allowed(session):
        return {"status": "paused"}
    from app.services.whatsapp import send_join_offer
    return await send_join_offer(session, data.account_id, data.group_id, str(data.event_id))


class AccountIn(BaseModel):
    nickname: str = Field(min_length=1, max_length=100)


async def owned(session, identity, user):
    row = await session.scalar(select(WhatsAppAccount).where(WhatsAppAccount.id == identity, WhatsAppAccount.user_id == user.id))
    if not row:
        raise HTTPException(404, "Número não encontrado.")
    return row


@router.get("/accounts")
async def accounts(user=Depends(current_user), session=Depends(get_session)):
    rows = (await session.scalars(select(WhatsAppAccount).where(WhatsAppAccount.user_id == user.id)
                                 .order_by(WhatsAppAccount.created_at))).all()
    result = []
    for a in rows:
        stats = await account_stats(session, a)
        result.append({"id": a.id, "nickname": a.nickname, "phone_number": a.phone_number,
                       "status": a.status, "enabled": a.enabled,
                       "last_connected_at": a.last_connected_at,
                       "stats": stats, "delay_reason": eligibility(a, stats)})
    return result


@router.post("/accounts", status_code=201)
async def create_account(data: AccountIn, user=Depends(current_user), session=Depends(get_session)):
    await session.scalar(select(User).where(User.id == user.id).with_for_update())
    rows = (await session.scalars(select(WhatsAppAccount.id).where(WhatsAppAccount.user_id == user.id))).all()
    if len(rows) >= 4:
        raise HTTPException(422, "O painel suporta até quatro números por conta.")
    row = WhatsAppAccount(user_id=user.id, nickname=data.nickname.strip(), enabled=True)
    session.add(row)
    await session.commit()
    return {"id": row.id}


@router.delete("/accounts/{identity}", status_code=204)
async def remove_account(identity: UUID, user=Depends(current_user), session=Depends(get_session)):
    row = await owned(session, identity, user)
    if row.status not in {"disconnected", "logged_out"} or row.enabled:
        raise HTTPException(409, "Desconecte o número antes de removê-lo.")
    if await session.scalar(select(WhatsAppPublication.id).where(WhatsAppPublication.account_id == identity).limit(1)):
        raise HTTPException(409, "Este número possui histórico de publicações. Mantenha-o pausado para preservar os registros.")
    await session.execute(delete(WhatsAppEvent).where(WhatsAppEvent.account_id == identity))
    await session.execute(delete(WhatsAppDestination).where(WhatsAppDestination.account_id == identity))
    await session.delete(row)
    await session.commit()


@router.post("/accounts/{identity}/connect")
async def connect(identity: UUID, user=Depends(current_user), session=Depends(get_session)):
    row = await owned(session, identity, user)
    result = await bridge("POST", f"/accounts/{identity}/connect")
    row.enabled = True
    await session.commit()
    return result


@router.get("/accounts/{identity}/connection")
async def connection(identity: UUID, user=Depends(current_user), session=Depends(get_session)):
    row = await owned(session, identity, user)
    result = await sync_connection(session, row)
    await session.commit()
    return result


@router.post("/accounts/{identity}/disconnect")
async def disconnect(identity: UUID, user=Depends(current_user), session=Depends(get_session)):
    row = await owned(session, identity, user)
    await bridge("POST", f"/accounts/{identity}/disconnect")
    row.enabled, row.status = False, "disconnected"
    session.add(WhatsAppEvent(account_id=row.id, kind="disconnected", detail="Desconectado pelo usuário"))
    await session.commit()
    return {"disconnected": True}


@router.post("/accounts/{identity}/groups")
async def sync_groups(identity: UUID, user=Depends(current_user), session=Depends(get_session)):
    await owned(session, identity, user)
    groups = await bridge("GET", f"/accounts/{identity}/groups")
    old = (await session.scalars(select(WhatsAppDestination).where(WhatsAppDestination.account_id == identity))).all()
    by_jid = {d.group_id: d for d in old}
    for row in old:
        row.active = False
    for group in groups.get("groups", []):
        jid = group["id"]
        if jid in by_jid:
            by_jid[jid].name, by_jid[jid].active = group["name"][:200], True
        else:
            session.add(WhatsAppDestination(user_id=user.id, account_id=identity, group_id=jid, name=group["name"][:200]))
    await session.commit()
    return {"count": len(groups.get("groups", []))}


@router.get("/destinations")
async def destinations(user=Depends(current_user), session=Depends(get_session)):
    rows = (await session.scalars(select(WhatsAppDestination).where(WhatsAppDestination.user_id == user.id,
                                                                  WhatsAppDestination.active.is_(True)))).all()
    return [{"id": d.id, "account_id": d.account_id, "group_id": d.group_id, "name": d.name, "selected": d.selected} for d in rows]


class SelectionIn(BaseModel):
    selected: bool


@router.patch("/destinations/{identity}")
async def select_destination(identity: UUID, data: SelectionIn, user=Depends(current_user), session=Depends(get_session)):
    row = await session.scalar(select(WhatsAppDestination).where(
        WhatsAppDestination.id == identity, WhatsAppDestination.user_id == user.id))
    if not row:
        raise HTTPException(404, "Grupo não encontrado.")
    row.selected = data.selected
    await session.commit()
    return {"saved": True}


class PlanIn(BaseModel):
    offer_id: UUID
    group_ids: list[str] = Field(min_length=1, max_length=20)
    text: str = Field(min_length=20, max_length=1024)
    request_key: UUID
    scheduled_for: datetime | None = None

    @field_validator("scheduled_for")
    @classmethod
    def timezone_required(cls, value):
        if value and value.tzinfo is None:
            raise ValueError("Informe a data com fuso horário.")
        return value


async def make_plan(data, user, session):
    offer = await session.scalar(select(Offer).where(Offer.id == data.offer_id, Offer.user_id == user.id)
                                 .options(selectinload(Offer.product)))
    if not offer:
        raise HTTPException(404, "Oferta não encontrada.")
    require_valid_link(offer, offer.product.marketplace)
    rows = (await session.execute(select(WhatsAppDestination, WhatsAppAccount)
        .join(WhatsAppAccount, WhatsAppAccount.id == WhatsAppDestination.account_id)
        .where(WhatsAppDestination.user_id == user.id, WhatsAppDestination.active.is_(True),
               WhatsAppDestination.group_id.in_(data.group_ids), WhatsAppAccount.user_id == user.id))).all()
    stats = {a.id: await account_stats(session, a) for _, a in rows}
    allocated = {}
    plan = []
    for group in dict.fromkeys(data.group_ids):
        options = [(d, a) for d, a in rows if d.group_id == group and a.enabled and a.status == "connected"]
        options.sort(key=lambda pair: (stats[pair[1].id]["pending"] + allocated.get(pair[1].id, 0), str(pair[1].id)))
        if not options:
            plan.append({"group_id": group, "blocked": "Nenhum número conectado e habilitado neste grupo."})
            continue
        dest, account = options[0]
        allocated[account.id] = allocated.get(account.id, 0) + 1
        plan.append({"group_id": group, "destination_id": dest.id, "destination": dest.name,
                     "account_id": account.id, "account": account.nickname,
                     "delay_reason": eligibility(account, stats[account.id]),
                     "blocked": None})
    return plan


@router.post("/preview")
async def preview(data: PlanIn, user=Depends(current_user), session=Depends(get_session)):
    return {"plan": await make_plan(data, user, session)}


@router.post("/enqueue")
async def enqueue(data: PlanIn, user=Depends(current_user), session=Depends(get_session)):
    # Serialize per-user enqueue, including double clicks and group deduplication across numbers.
    await session.scalar(select(User).where(User.id == user.id).with_for_update())
    plan = await make_plan(data, user, session)
    if any(p["blocked"] for p in plan):
        raise HTTPException(409, "Há grupos sem número disponível. Revise a seleção.")
    ids = []
    for p in plan:
        old = await session.scalar(select(WhatsAppPublication).where(WhatsAppPublication.user_id == user.id,
            WhatsAppPublication.group_id == p["group_id"], WhatsAppPublication.request_key == str(data.request_key)))
        if old:
            ids.append(old.id)
            continue
        duplicate = await session.scalar(select(WhatsAppPublication.id).where(WhatsAppPublication.user_id == user.id,
            WhatsAppPublication.group_id == p["group_id"], WhatsAppPublication.offer_id == data.offer_id,
            WhatsAppPublication.status.in_(["pending", "processing", "sent"]),
            WhatsAppPublication.created_at >= datetime.now(UTC) - timedelta(days=30)))
        if duplicate:
            raise HTTPException(409, "Esta oferta já está na fila ou foi enviada a um dos grupos nos últimos 30 dias.")
        row = WhatsAppPublication(user_id=user.id, account_id=p["account_id"], destination_id=p["destination_id"],
            group_id=p["group_id"], offer_id=data.offer_id, request_key=str(data.request_key), text=data.text,
            scheduled_for=data.scheduled_for or datetime.now(UTC))
        session.add(row)
        await session.flush()
        ids.append(row.id)
    await session.commit()
    return {"ids": ids}


@router.get("/queue")
async def queue(user=Depends(current_user), session=Depends(get_session)):
    rows = (await session.execute(select(WhatsAppPublication, WhatsAppAccount.nickname, WhatsAppDestination.name, Offer, Product.title)
        .join(WhatsAppAccount, WhatsAppAccount.id == WhatsAppPublication.account_id)
        .join(WhatsAppDestination, WhatsAppDestination.id == WhatsAppPublication.destination_id)
        .join(Offer, Offer.id == WhatsAppPublication.offer_id)
        .join(Product, Product.id == Offer.product_id)
        .where(WhatsAppPublication.user_id == user.id).order_by(WhatsAppPublication.created_at.desc()).limit(100))).all()
    return [{"id": p.id, "offer_id": p.offer_id, "account": account, "destination": dest, "text": p.text,
             "name": title, "value": offer.price_snapshot, "mined_at": offer.created_at,
             "potential_return": offer.estimated_direct_commission,
             "status": p.status, "error": p.error, "scheduled_for": p.scheduled_for, "sent_at": p.sent_at,
             "can_resolve": bool(p.status == "processing" and p.started_at and aware(p.started_at) <= datetime.now(UTC) - timedelta(minutes=5))}
            for p, account, dest, offer, title in rows]


class ActionIn(BaseModel):
    action: Literal["send", "cancel", "retry", "confirmed_sent", "confirmed_absent"]


@router.post("/queue/{identity}/action")
async def action(identity: UUID, data: ActionIn, user=Depends(current_user), session=Depends(get_session)):
    if data.action == "send":
        return await send_now(session, identity, user.id)
    row = await session.scalar(select(WhatsAppPublication).where(WhatsAppPublication.id == identity,
        WhatsAppPublication.user_id == user.id).with_for_update())
    if not row:
        raise HTTPException(404, "Publicação não encontrada.")
    if data.action in {"confirmed_sent", "confirmed_absent"}:
        if row.status != "processing" or not row.started_at or aware(row.started_at) > datetime.now(UTC) - timedelta(minutes=5):
            raise HTTPException(409, "Aguarde cinco minutos e confira o grupo.")
        row.status = "sent" if data.action == "confirmed_sent" else "failed"
        row.sent_at = datetime.now(UTC) if row.status == "sent" else None
        row.error = "Resultado conferido manualmente pelo usuário."
    elif data.action == "cancel" and row.status == "pending":
        row.status = "cancelled"
    elif data.action == "retry" and row.status == "failed":
        await session.scalar(select(User).where(User.id == user.id).with_for_update())
        duplicate = await session.scalar(select(WhatsAppPublication.id).where(
            WhatsAppPublication.user_id == user.id, WhatsAppPublication.offer_id == row.offer_id,
            WhatsAppPublication.group_id == row.group_id, WhatsAppPublication.id != row.id,
            WhatsAppPublication.status.in_(["pending", "processing", "sent"]),
            WhatsAppPublication.created_at >= datetime.now(UTC) - timedelta(days=30)).limit(1))
        if duplicate:
            raise HTTPException(409, "Já existe outro envio desta oferta para o grupo.")
        # A new bridge id is required for a new explicit attempt. Keep previous attempt for audit.
        new = WhatsAppPublication(user_id=user.id, account_id=row.account_id, destination_id=row.destination_id,
            group_id=row.group_id, offer_id=row.offer_id, request_key=str(uuid4()), text=row.text,
            scheduled_for=max(aware(row.scheduled_for), datetime.now(UTC)),
            candidate_id=row.candidate_id, expires_at=row.expires_at, priority=row.priority)
        row.status = "retried"
        session.add(new)
    else:
        raise HTTPException(409, "Ação incompatível com o estado da publicação.")
    await session.commit()
    return {"saved": True}
