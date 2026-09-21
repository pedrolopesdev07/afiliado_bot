"""Independent WhatsApp delivery; unknown outcomes are never retried automatically."""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select

from app.core.config import get_settings
from app.db.base import WhatsAppAccount, WhatsAppEvent, WhatsAppPublication
from app.services.queue_diagnostics import aware


async def bridge(method, path, data=None):
    settings = get_settings()
    if not settings.whatsapp_bridge_token:
        raise HTTPException(503, "Configure o serviço WhatsApp e seu token no backend.")
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.request(method, settings.whatsapp_bridge_url.rstrip("/") + path,
                                            headers={"Authorization": f"Bearer {settings.whatsapp_bridge_token}"}, json=data)
        if not response.is_success:
            raise HTTPException(503, "O serviço WhatsApp não concluiu a operação. Verifique a conexão do número.")
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "Serviço WhatsApp indisponível. Verifique se ele está em execução.") from exc


async def account_stats(session, account, now=None):
    now = now or datetime.now(UTC)
    rows = (await session.scalars(select(WhatsAppPublication).where(
        WhatsAppPublication.account_id == account.id,
        or_(WhatsAppPublication.started_at >= now - timedelta(days=7),
            WhatsAppPublication.status.in_(["pending", "processing"]))))).all()
    # Include all attempts whose result is unresolved in capacity and pacing.
    attempts = [aware(r.started_at) for r in rows if r.started_at and aware(r.started_at) >= now - timedelta(days=7)]
    sent = sum(r.status == "sent" for r in rows)
    failures = sum(r.status in {"failed", "retried"} for r in rows)
    day = sum(t >= now - timedelta(hours=24) for t in attempts)
    hour = sum(t >= now - timedelta(hours=1) for t in attempts)
    pending = sum(r.status == "pending" for r in rows)
    events = (await session.scalars(select(WhatsAppEvent).where(WhatsAppEvent.account_id == account.id)
                                   .order_by(WhatsAppEvent.created_at.desc()).limit(10))).all()
    restricted = account.restricted_until and aware(account.restricted_until) > now
    load = round(100 * max(day / max(1, account.daily_limit), hour / max(1, account.hourly_limit)))
    return {"attempts_24h": day, "attempts_1h": hour, "sent_7d": sent, "failed_7d": failures,
            "pending": pending, "load_percent": load, "last_attempt": max(attempts, default=None),
            "capacity_24h": max(0, account.daily_limit - day - pending),
            "days_registered": max(0, (now - aware(account.created_at)).days),
            "restricted": bool(restricted), "lifetime_prediction": None,
            "events": [{"kind": e.kind, "detail": e.detail, "at": e.created_at} for e in events]}


def eligibility(account, stats, now=None):
    now = now or datetime.now(UTC)
    if not account.enabled:
        return "Número pausado"
    if account.status != "connected":
        return "Número desconectado"
    if stats["restricted"]:
        return "Restrição registrada pelo usuário"
    hour = now.astimezone(ZoneInfo("America/Sao_Paulo")).hour
    start, end = account.start_hour, account.end_hour
    allowed = start == end or (start <= hour < end if start < end else hour >= start or hour < end)
    if not allowed:
        return "Fora do horário permitido (Brasília)"
    if stats["attempts_24h"] >= account.daily_limit:
        return "Limite das últimas 24 horas"
    if stats["attempts_1h"] >= account.hourly_limit:
        return "Limite da última hora"
    last = stats["last_attempt"]
    if last and last + timedelta(seconds=account.min_interval_seconds) > now:
        return "Intervalo entre tentativas"
    return None


async def sync_connection(session, account):
    result = await bridge("GET", f"/accounts/{account.id}")
    status = result.get("status", "disconnected")
    if status not in {"connected", "disconnected", "connecting", "qr", "logged_out"}:
        status = "disconnected"
    if status != account.status:
        session.add(WhatsAppEvent(account_id=account.id, kind=status, detail=f"Conexão: {status}"))
        if status == "connected":
            account.last_connected_at = datetime.now(UTC)
    account.status = status
    account.phone_number = result.get("phone") or account.phone_number
    return result


async def process_queue(session):
    ids = (await session.scalars(select(WhatsAppAccount.id).where(WhatsAppAccount.enabled.is_(True)))).all()
    processed = 0
    for identity in ids:
        # Account lock serializes worker selection; persisted processing blocks after commit/crash.
        account = await session.scalar(select(WhatsAppAccount).where(WhatsAppAccount.id == identity)
                                       .with_for_update(skip_locked=True))
        if not account:
            continue
        unknown = await session.scalar(select(WhatsAppPublication.id).where(
            WhatsAppPublication.account_id == identity, WhatsAppPublication.status == "processing"))
        if unknown:
            await session.commit()
            continue
        try:
            await sync_connection(session, account)
        except HTTPException:
            await session.rollback()
            continue
        stats = await account_stats(session, account)
        if eligibility(account, stats):
            await session.commit()
            continue
        row = await session.scalar(select(WhatsAppPublication).where(
            WhatsAppPublication.account_id == identity, WhatsAppPublication.status == "pending",
            WhatsAppPublication.scheduled_for <= datetime.now(UTC))
            .order_by(WhatsAppPublication.scheduled_for, WhatsAppPublication.created_at)
            .with_for_update(skip_locked=True).limit(1))
        if not row:
            await session.commit()
            continue
        await deliver(session, account, row)
        processed += 1
    return processed


async def deliver(session, account, row):
    row.status, row.started_at = "processing", datetime.now(UTC)
    await session.commit()
    try:
        result = await bridge("POST", f"/accounts/{account.id}/send",
                              {"id": str(row.id), "group_id": row.group_id, "text": row.text})
    except HTTPException:
        row.error = "Resultado incerto. Confira o grupo antes de resolver a tentativa."
    else:
        if result.get("status") == "sent" and result.get("message_id"):
            row.status, row.sent_at, row.message_id = "sent", datetime.now(UTC), result["message_id"]
        elif result.get("status") == "rejected":
            row.status, row.error = "failed", "Envio não iniciado: número ou grupo indisponível."
        else:
            row.error = "Resultado incerto. Confira o grupo antes de resolver a tentativa."
    await session.commit()


async def send_now(session, identity, user_id):
    account_id = await session.scalar(select(WhatsAppPublication.account_id).where(
        WhatsAppPublication.id == identity, WhatsAppPublication.user_id == user_id))
    if not account_id:
        raise HTTPException(404, "Publica??o n?o encontrada.")
    # Same lock order as the worker: account first, publication second.
    account = await session.scalar(select(WhatsAppAccount).where(
        WhatsAppAccount.id == account_id, WhatsAppAccount.user_id == user_id).with_for_update())
    row = await session.scalar(select(WhatsAppPublication).where(
        WhatsAppPublication.id == identity, WhatsAppPublication.user_id == user_id)
        .with_for_update().execution_options(populate_existing=True))
    if not account or row.status != "pending":
        raise HTTPException(409, "Somente publica??es aguardando podem ser enviadas agora.")
    if await session.scalar(select(WhatsAppPublication.id).where(
        WhatsAppPublication.account_id == account_id, WhatsAppPublication.status == "processing").limit(1)):
        raise HTTPException(409, "H? um envio em andamento ou sem confirma??o neste n?mero. Confira o grupo primeiro.")
    await sync_connection(session, account)
    if account.status != "connected":
        raise HTTPException(409, "Conecte o n?mero antes de publicar.")
    if account.restricted_until and aware(account.restricted_until) > datetime.now(UTC):
        raise HTTPException(409, "O n?mero possui uma restri??o registrada. Aguarde sua libera??o.")
    await deliver(session, account, row)
    return {"saved": True, "status": row.status}
