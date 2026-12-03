"""Control-plane reconciliation for dedicated worker VMs. Shared services live elsewhere."""

import logging
import os
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.db.session import engine
from app.services.cloud_providers import ADAPTERS
from app.services.infrastructure import event, in_window, lock


async def observe_node(provider, name):
    adapter = ADAPTERS[provider]()
    report = await adapter.observe()
    async with engine.begin() as db:
        # Serialize commands with worker handover, including across controllers.
        if not await lock(db):
            return
        row = (
            await db.execute(
                text("""SELECT n.*, c.active,c.maintenance, now() AS db_now
            FROM ofertabot_infra.nodes n CROSS JOIN ofertabot_infra.control c
            WHERE n.name=:n AND n.provider=:p FOR UPDATE OF n"""),
                {"n": name, "p": provider},
            )
        ).first()
        if not row:
            return
        if row.power_state != report.state:
            await event(db, f"{name} · provedor · {report.state}")
        await db.execute(
            text("""UPDATE ofertabot_infra.nodes SET power_state=:s, provider_seen=now(),
            free_verified=:f, provider_deadline=:d,cooldown_until=:c WHERE name=:n"""),
            dict(n=name, s=report.state, f=report.free, d=report.deadline, c=report.cooldown),
        )
        day = row.db_now.astimezone(
            ZoneInfo(os.getenv("INFRA_TIMEZONE", "America/Fortaleza"))
        ).date()
        command = None
        open_now = in_window(row.db_now)
        if not row.enabled or os.getenv(provider.upper() + "_MANAGE_POWER") != "1":
            return
        if (
            not row.maintenance
            and open_now
            and row.active is None
            and report.free is True
            and report.state in {"STOPPED", "SUSPENDED"}
            and row.last_start_day != day
            and (not report.cooldown or report.cooldown <= row.db_now)
        ):
            command = "start"
        # A temporary lack of a leader during business hours never shuts down the old machine.
        if not open_now and row.active is None and report.state == "RUNNING":
            command = "stop"
        if command:
            key = f"ofertabot-{name}-{day}-{command}"
            if row.last_command == key:
                return
            await adapter.power(command, key)
            await db.execute(
                text("""UPDATE ofertabot_infra.nodes SET last_command=:k,
                last_start_day=CASE WHEN :start THEN :day ELSE last_start_day END WHERE name=:n"""),
                dict(k=key, start=command == "start", day=day, n=name),
            )
            await event(db, f"{name} · solicitação de {command} aceita")


async def observe_providers():
    for provider in ADAPTERS:
        name = os.getenv(provider.upper() + "_NODE")
        if name:
            try:
                await observe_node(provider, name)
            except Exception as exc:
                logging.warning("infra provider %s: %s", provider, type(exc).__name__)
