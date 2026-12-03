"""Coordination through PostgreSQL. One transaction holds the execution lock across business commits."""

import asyncio
import json
import logging
import os
import platform
import re
import shutil
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal, engine

LOCK = 724653901


def in_window(now):
    local = now.astimezone(ZoneInfo(os.getenv("INFRA_TIMEZONE", "America/Fortaleza")))
    days = {int(n) for n in os.getenv("INFRA_DAYS", "0,1,2,3,4,5,6").split(",")}
    start = time.fromisoformat(os.getenv("INFRA_START", "08:00"))
    end = time.fromisoformat(os.getenv("INFRA_END", "22:00"))
    if os.getenv("INFRA_24H") == "1":
        return local.weekday() in days
    if start >= end:
        raise ValueError("INFRA_START deve ser anterior a INFRA_END")
    return local.weekday() in days and start <= local.time() < end


async def broker_ready():
    redis = Redis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        return bool(await redis.ping())
    finally:
        await redis.aclose()


async def readiness():
    async def check():
        async with engine.connect() as db:
            await db.execute(text("SELECT 1 FROM ofertabot_infra.control WHERE id=1"))
        return await broker_ready()

    try:
        return await asyncio.wait_for(check(), 4)
    except Exception:
        return False


async def event(db, detail, notify=False):
    await db.execute(
        text("INSERT INTO ofertabot_infra.events(detail,notify_pending) VALUES (:detail,:notify)"),
        {"detail": detail, "notify": notify},
    )


async def notify_failure():
    url = os.getenv("INFRA_ALERT_WEBHOOK")
    if not url or not url.startswith("https://"):
        return
    async with engine.begin() as db:
        row = (
            await db.execute(
                text("""SELECT id,at,detail FROM ofertabot_infra.events WHERE notify_pending
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
        ).first()
        if row:
            async with httpx.AsyncClient(timeout=4) as client:
                response = await client.post(
                    url, json={"event_id": row.id, "at": row.at.isoformat(), "detail": row.detail}
                )
                response.raise_for_status()
            await db.execute(
                text("UPDATE ofertabot_infra.events SET notify_pending=false WHERE id=:id"),
                {"id": row.id},
            )


async def lock(db):
    return await db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK})


NODE_USAGE = """SELECT n.*,coalesce(u.minutes,0) AS used_minutes,u.last_slot
    FROM ofertabot_infra.nodes n LEFT JOIN ofertabot_infra.usage u
    ON u.name=n.name AND u.month=date_trunc('month', now() AT TIME ZONE 'UTC')::date"""


def eligible(node, now):
    if (
        node.monthly_minutes is not None
        and node.used_minutes >= node.monthly_minutes - node.reserve_minutes
        and node.last_slot != int(now.timestamp() // 60)
    ):
        return False
    if node.provider == "instabox":
        if (
            node.free_verified is not True
            or node.power_state != "RUNNING"
            or not node.provider_seen
            or node.provider_seen < now - timedelta(seconds=90)
            or not node.provider_deadline
            or node.provider_deadline <= now + timedelta(minutes=node.reserve_minutes)
        ):
            return False
    return (
        node.enabled
        and node.ready
        and node.heartbeat is not None
        and node.heartbeat >= now - timedelta(seconds=45)
        and (node.deadline is None or node.deadline > now + timedelta(minutes=node.reserve_minutes))
    )


async def reconcile():
    async with engine.begin() as db:
        # Renew even while a publication holds the lock. A switch waits for completion.
        await db.execute(text("UPDATE ofertabot_infra.control SET heartbeat=now() WHERE id=1"))
        if not await lock(db):
            return
        ctl = (await db.execute(text("SELECT * FROM ofertabot_infra.control"))).one()
        now = await db.scalar(text("SELECT now()"))
        nodes = (
            await db.execute(text(NODE_USAGE + " ORDER BY n.priority,n.name FOR UPDATE OF n"))
        ).all()
        open_now = in_window(now)
        selected = (
            next((n.name for n in nodes if eligible(n, now)), None)
            if open_now and not ctl.maintenance
            else None
        )
        if selected:
            await db.execute(
                text("""INSERT INTO ofertabot_infra.usage(name,month,minutes,last_slot)
                VALUES (:n,date_trunc('month', now() AT TIME ZONE 'UTC')::date,1,:slot)
                ON CONFLICT(name,month) DO UPDATE SET minutes=ofertabot_infra.usage.minutes+1,
                last_slot=excluded.last_slot WHERE ofertabot_infra.usage.last_slot<excluded.last_slot"""),
                {"n": selected, "slot": int(now.timestamp() // 60)},
            )
        reason = (
            "Manutenção"
            if ctl.maintenance
            else "Fora do expediente"
            if not open_now
            else "Em operação"
            if selected
            else "Nenhum servidor pronto"
        )
        for node in nodes:
            state = (
                "SUSPENDED"
                if not node.enabled
                else "OFFLINE"
                if not node.heartbeat
                else "UNAVAILABLE"
                if node.heartbeat < now - timedelta(seconds=45)
                else "DEGRADED"
                if not node.ready
                else "ONLINE"
            )
            if state != node.state:
                await db.execute(
                    text("UPDATE ofertabot_infra.nodes SET state=:s WHERE name=:n"),
                    {"s": state, "n": node.name},
                )
                await event(db, f"{node.name} · {node.state} → {state}")
        if (selected, reason) != (ctl.active, ctl.reason):
            await db.execute(
                text("UPDATE ofertabot_infra.control SET active=:n, reason=:reason"),
                {"n": selected, "reason": reason},
            )
            await event(
                db,
                f"{ctl.active or '—'} → {selected or '—'} · {reason}",
                notify=reason == "Nenhum servidor pronto",
            )


async def welcomes_allowed(session):
    if session.get_bind().dialect.name == "sqlite":
        return True  # Standalone SQLite has no multi-host control plane.
    row = (
        await session.execute(
            text("""SELECT EXISTS(SELECT FROM ofertabot_infra.nodes) AS managed,
        active,maintenance,heartbeat,now() AS db_now FROM ofertabot_infra.control""")
        )
    ).one()
    return not row.managed or (
        not row.maintenance
        and row.active
        and row.heartbeat
        and row.heartbeat > row.db_now - timedelta(seconds=45)
        and in_window(row.db_now)
    )


async def heartbeat(name):
    from app.services.infra_telemetry import system_sample

    ready = await readiness()
    api_url = os.getenv("INFRA_API_ORIGIN")
    if ready and (api_url or get_settings().app_env == "production"):
        try:
            async with httpx.AsyncClient(timeout=4) as client:
                api = await client.get(api_url.rstrip("/") + "/ready")
                bridge = await client.get(
                    get_settings().whatsapp_bridge_url.rstrip("/") + "/health",
                    headers={"Authorization": "Bearer " + get_settings().whatsapp_bridge_token},
                )
                ready = (
                    api.is_success
                    and api.json().get("ready") is True
                    and bridge.is_success
                    and bridge.json().get("status") == "ok"
                )
        except (ValueError, AttributeError, httpx.HTTPError):
            ready = False
    deadline = os.getenv("INFRA_RUN_DEADLINE")
    if deadline:
        deadline = datetime.fromisoformat(deadline)
        if deadline.tzinfo is None:
            raise ValueError("INFRA_RUN_DEADLINE precisa de fuso")
    async with engine.begin() as db:
        await db.execute(
            text("""UPDATE ofertabot_infra.nodes SET heartbeat=now(), ready=:ready,
            architecture=:arch, disk_free_bytes=:disk, telemetry=CAST(:sample AS jsonb), deadline=:deadline WHERE name=:name"""),
            dict(
                sample=json.dumps(system_sample()),
                ready=ready,
                arch=platform.machine(),
                disk=shutil.disk_usage("/").free,
                deadline=deadline,
                name=name,
            ),
        )


async def managed_tick(name, task, function):
    async with engine.begin() as fence:
        if not await lock(fence):
            return
        # Commit the minute claim before invoking any external service. A crashed
        # invocation is never replayed by a second node within the same minute.
        async with engine.begin() as db:
            row = (
                await db.execute(
                    text(
                        """SELECT n.*, now() AS db_now FROM ofertabot_infra.control c
                JOIN ("""
                        + NODE_USAGE
                        + """) n ON n.name=c.active WHERE n.name=:name
                AND NOT c.maintenance AND c.heartbeat > now()-interval '45 seconds'"""
                    ),
                    {"name": name},
                )
            ).first()
            if (
                not row
                or row.last_slot != int(row.db_now.timestamp() // 60)
                or not eligible(row, row.db_now)
                or not in_window(row.db_now)
            ):
                return
            claim = await db.scalar(
                text("""INSERT INTO ofertabot_infra.ticks(task,slot)
                VALUES (:task, floor(extract(epoch FROM now())/60)::bigint)
                ON CONFLICT(task) DO UPDATE SET slot=excluded.slot
                WHERE ofertabot_infra.ticks.slot < excluded.slot RETURNING slot"""),
                {"task": task},
            )
            if claim is None:
                return
        async with SessionLocal() as session:
            await function(session)


async def loop(callback, seconds):
    delay = seconds
    while True:
        try:
            await callback()
            delay = seconds
        except Exception as exc:
            logging.error("infra %s: %s", callback.__name__, type(exc).__name__)
            delay = min(delay * 2, 60)
        await asyncio.sleep(delay)


async def main(role):
    if role == "controller":
        from app.services.infra_power import observe_providers

        await asyncio.gather(
            loop(reconcile, 10), loop(observe_providers, 25), loop(notify_failure, 30)
        )
    elif role == "agent":
        from app.services.automation import scan_due_rules
        from app.services.whatsapp import process_queue

        name = os.environ["INFRA_NODE"]
        if not re.fullmatch(r"[a-z0-9-]{1,64}", name):
            raise ValueError("INFRA_NODE inválido")

        async def report():
            await heartbeat(name)

        async def work():
            await managed_tick(name, "automation", scan_due_rules)
            await managed_tick(name, "whatsapp", process_queue)

        await asyncio.gather(loop(report, 10), loop(work, 5))
    else:
        raise ValueError("Use controller ou agent")


if __name__ == "__main__":
    import sys

    asyncio.run(main(sys.argv[1]))
