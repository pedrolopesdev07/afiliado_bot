"""Independent WhatsApp delivery; unknown outcomes are never retried automatically."""
from datetime import UTC, datetime, timedelta
from random import Random, SystemRandom
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select

from app.core.config import get_settings
from app.db.base import (
    AutomationSettings,
    Offer,
    Product,
    WhatsAppAccount,
    WhatsAppDestination,
    WhatsAppEvent,
    WhatsAppPublication,
)
from app.services.affiliate_lifetime import lifetime, require_valid_link
from app.services.publication_planning import PublicationPolicy, queue_order_key, random_slot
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
    return {"attempts_24h": day, "attempts_1h": hour, "sent_7d": sent, "failed_7d": failures,
            "pending": pending, "last_attempt": max(attempts, default=None),
            "days_registered": max(0, (now - aware(account.created_at)).days),
            "events": [{"kind": e.kind, "detail": e.detail, "at": e.created_at} for e in events]}


def eligibility(account, stats, now=None):
    now = now or datetime.now(UTC)
    if not account.enabled:
        return "Número pausado"
    if account.status != "connected":
        return "Número desconectado"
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
        # Fresh attempts serialize sends; stale unknown attempts stay isolated without retries.
        account = await session.scalar(select(WhatsAppAccount).where(WhatsAppAccount.id == identity)
                                       .with_for_update(skip_locked=True))
        if not account:
            continue
        unknown = await session.scalar(select(WhatsAppPublication.id).where(
            WhatsAppPublication.account_id == identity, WhatsAppPublication.status == "processing",
            or_(WhatsAppPublication.started_at.is_(None),
                WhatsAppPublication.started_at > datetime.now(UTC) - timedelta(minutes=5))).limit(1))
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
        settings = await session.scalar(select(AutomationSettings).where(
            AutomationSettings.user_id == account.user_id))
        policy = PublicationPolicy.model_validate(settings.publication_policy or {}) if settings else PublicationPolicy()
        rows = (await session.execute(select(
            WhatsAppPublication, Offer.price_snapshot, Product.title, Product.category,
            Product.marketplace,
        ).join(Offer, Offer.id == WhatsAppPublication.offer_id)
            .join(Product, Product.id == Offer.product_id)
            .where(
                WhatsAppPublication.account_id == identity,
                WhatsAppPublication.status == "pending",
                WhatsAppPublication.scheduled_for <= datetime.now(UTC),
            )
            .order_by(
                WhatsAppPublication.priority.desc(),
                WhatsAppPublication.scheduled_for,
                WhatsAppPublication.created_at,
            )
            .with_for_update(skip_locked=True, of=WhatsAppPublication))).all()
        rows.sort(key=lambda result: (
            -result[0].priority,
            -int(result[4] == policy.preferred_marketplace),
            queue_order_key(policy.queue_order, result[1], result[2], result[0].id, result[3] or "", policy.queue_random_seed),
            result[0].scheduled_for,
            result[0].created_at,
        ))
        for row, _, _, _, _ in rows:
            reason, _ = await automation_delay(session, account, row)
            if reason == "expired":
                row.status, row.error = "cancelled", "Prazo encerrado."
            if reason != "ready":
                continue
            await deliver(session, account, row)
            processed += 1
            break
        await session.commit()
    return processed


async def deliver(session, account, row):
    offer = await session.get(Offer, row.offer_id)
    product = await session.get(Product, offer.product_id)
    require_valid_link(offer, product.marketplace)
    settings = await session.scalar(select(AutomationSettings).where(AutomationSettings.user_id == account.user_id))
    policy = PublicationPolicy.model_validate(settings.publication_policy or {}) if settings else PublicationPolicy()
    delay = (SystemRandom().randint(policy.typing_min_seconds, policy.typing_max_seconds)
             if policy.typing_random else policy.typing_min_seconds) if policy.typing_enabled else 0
    row.status, row.started_at = "processing", datetime.now(UTC)
    await session.commit()
    try:
        result = await bridge("POST", f"/accounts/{account.id}/send",
                              {"id": str(row.id), "group_id": row.group_id, "text": row.text,
                               "image_url": product.image_url, "typing_seconds": delay})
    except HTTPException:
        row.error = "Resultado incerto. Confira o grupo antes de resolver a tentativa."
    else:
        if result.get("status") == "sent" and result.get("message_id"):
            row.status, row.sent_at, row.message_id = "sent", datetime.now(UTC), result["message_id"]
        elif result.get("status") == "deferred":
            row.status, row.started_at = "pending", None
            row.scheduled_for = datetime.now(UTC) + timedelta(minutes=2)
            row.error = "Consulta ao grupo indisponível. Nova tentativa em 2 minutos; envio não iniciado."
        elif result.get("status") == "rejected":
            row.status, row.error = "failed", "Envio não iniciado: número ou grupo indisponível."
        else:
            row.error = "Resultado incerto. Confira o grupo antes de resolver a tentativa."
    await session.commit()


async def send_join_offer(session, account_id, group_id, event_id):
    # Serialize joins with normal delivery, and persist deduplication with its claim.
    account = await session.scalar(select(WhatsAppAccount).where(
        WhatsAppAccount.id == account_id).with_for_update())
    if not account or not account.enabled:
        return {"status": "paused"}
    if await session.scalar(select(WhatsAppEvent.id).where(
        WhatsAppEvent.account_id == account_id, WhatsAppEvent.kind == "join_offer",
        WhatsAppEvent.detail == event_id)):
        return {"status": "duplicate"}
    session.add(WhatsAppEvent(account_id=account_id, kind="join_offer", detail=event_id))
    now = datetime.now(UTC)
    rows = (await session.scalars(select(WhatsAppPublication).join(
        WhatsAppDestination, WhatsAppDestination.id == WhatsAppPublication.destination_id
    ).where(
        WhatsAppPublication.account_id == account_id,
        WhatsAppPublication.user_id == account.user_id,
        WhatsAppPublication.group_id == group_id,
        WhatsAppPublication.status == "pending",
        WhatsAppDestination.active.is_(True),
        or_(WhatsAppPublication.candidate_id.is_(None), WhatsAppDestination.selected.is_(True)),
        or_(WhatsAppPublication.expires_at.is_(None), WhatsAppPublication.expires_at > now),
    ).order_by(WhatsAppPublication.priority.desc(), WhatsAppPublication.scheduled_for,
               WhatsAppPublication.created_at))).all()
    for row in rows:
        offer = await session.get(Offer, row.offer_id)
        product = await session.get(Product, offer.product_id)
        if lifetime(offer, product.marketplace, now)["affiliate_expired"]:
            continue
        result = await send_now(session, row.id, account.user_id)
        return {"status": result["status"]}
    await session.commit()
    return {"status": "empty"}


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
    destination = await session.get(WhatsAppDestination, row.destination_id)
    if not destination or not destination.active or (row.candidate_id and not destination.selected):
        raise HTTPException(409, "Selecione um grupo ativo antes de publicar.")
    if row.expires_at and aware(row.expires_at) <= datetime.now(UTC):
        raise HTTPException(409, "O prazo desta publicação já encerrou.")
    if await session.scalar(select(WhatsAppPublication.id).where(
        WhatsAppPublication.account_id == account_id, WhatsAppPublication.status == "processing").limit(1)):
        raise HTTPException(409, "H? um envio em andamento ou sem confirma??o neste n?mero. Confira o grupo primeiro.")
    await sync_connection(session, account)
    if account.status != "connected":
        raise HTTPException(409, "Conecte o n?mero antes de publicar.")
    await deliver(session, account, row)
    return {"saved": True, "status": row.status}


async def automation_delay(session, account, row, now=None):
    now = now or datetime.now(UTC)
    offer = await session.get(Offer, row.offer_id)
    product = await session.get(Product, offer.product_id)
    if lifetime(offer, product.marketplace, now)["affiliate_expired"]:
        return "affiliate_expired", None
    settings = await session.scalar(select(AutomationSettings).where(AutomationSettings.user_id == account.user_id))
    policy = PublicationPolicy.model_validate(settings.publication_policy or {}) if settings else PublicationPolicy()
    if row.expires_at and aware(row.expires_at) <= now or (policy.max_queue_age_hours and
            aware(row.created_at) + timedelta(hours=policy.max_queue_age_hours) <= now):
        return "expired", None
    dest = await session.get(WhatsAppDestination, row.destination_id)
    if not dest or not dest.active or (row.candidate_id and not dest.selected):
        return "destination", None
    if settings and not settings.enabled:
        return "paused", None
    if aware(row.scheduled_for) > now:
        return "scheduled", aware(row.scheduled_for)
    local = now.astimezone(ZoneInfo("America/Sao_Paulo"))
    if local.weekday() not in policy.allowed_weekdays:
        return "weekday", None
    if settings and not settings.run_all_day:
        minute, start, end = local.hour * 60 + local.minute, settings.allowed_start_minute, settings.allowed_end_minute
        if not (start <= minute < end if start <= end else minute >= start or minute < end):
            return "hours", None
    history = (await session.scalars(select(WhatsAppPublication).where(
        WhatsAppPublication.account_id == account.id, WhatsAppPublication.started_at.is_not(None)))).all()
    group_history = [aware(p.started_at) for p in history if p.destination_id == row.destination_id]
    last = max(group_history, default=None)
    slot = random_slot(policy, row.destination_id, now, last, aware(row.created_at), settings)
    if slot and slot > now:
        return "rhythm", slot
    if settings and last:
        interval = Random(f"{row.destination_id}:{last.isoformat()}").randint(
            settings.minimum_interval_minutes, max(settings.minimum_interval_minutes, settings.maximum_interval_minutes))
        if last + timedelta(minutes=interval) > now:
            return "rhythm", last + timedelta(minutes=interval)
    if settings and sum(aware(p.started_at) >= now - timedelta(hours=1) for p in history) >= settings.hourly_limit:
        return "hourly", None
    if policy.daily_limit and sum(aware(p.started_at) >= local.replace(hour=0, minute=0, second=0, microsecond=0) for p in history) >= policy.daily_limit:
        return "daily", None
    if eligibility(account, await account_stats(session, account, now), now):
        return "destination", None
    return "ready", None
