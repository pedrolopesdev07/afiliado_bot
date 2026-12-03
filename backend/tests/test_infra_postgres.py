"""Integration test for a dedicated, empty test database migrated to head."""

import asyncio
import os

import pytest
from sqlalchemy import text

from app.db.session import engine
from app.services import infrastructure as infra


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("INFRA_TEST_DATABASE") != "1", reason="requires a disposable PostgreSQL database"
)
async def test_handover_while_publishing(monkeypatch):
    assert engine.url.database.startswith("infra_test_")
    monkeypatch.setenv("INFRA_24H", "1")
    try:
        async with engine.begin() as db:
            await db.execute(
                text("""INSERT INTO ofertabot_infra.nodes(name,provider,priority,enabled,heartbeat,ready)
                VALUES ('first','oracle',1,true,now(),true),('second','manual',2,true,now(),true)""")
            )
            await db.execute(text("UPDATE ofertabot_infra.control SET maintenance=false"))
        await infra.reconcile()
        entered, finish = asyncio.Event(), asyncio.Event()
        calls = []

        async def task(_):
            calls.append("first")
            entered.set()
            await finish.wait()

        async def duplicate(_):
            pytest.fail("Duplicate tick")

        first = asyncio.create_task(infra.managed_tick("first", "whatsapp", task))
        await asyncio.wait_for(entered.wait(), 10)
        try:
            async with engine.begin() as db:
                await db.execute(
                    text("UPDATE ofertabot_infra.nodes SET ready=false WHERE name='first'")
                )
            await infra.reconcile()
            await infra.managed_tick("second", "whatsapp", duplicate)
            async with engine.connect() as db:
                assert (
                    await db.scalar(text("SELECT active FROM ofertabot_infra.control")) == "first"
                )
        finally:
            finish.set()
            await first
        await infra.reconcile()
        async with engine.connect() as db:
            assert await db.scalar(text("SELECT active FROM ofertabot_infra.control")) == "second"
        # Force the current minute in case a minute boundary passed during the test.
        async with engine.begin() as db:
            await db.execute(
                text(
                    "UPDATE ofertabot_infra.ticks SET slot=floor(extract(epoch FROM now())/60)::bigint"
                )
            )
        await infra.managed_tick("second", "whatsapp", duplicate)
        async with engine.begin() as db:
            await db.execute(
                text("UPDATE ofertabot_infra.nodes SET heartbeat=now()-interval '2 minutes'")
            )
        await infra.reconcile()
        async with engine.connect() as db:
            assert await db.scalar(text("SELECT active FROM ofertabot_infra.control")) is None
        assert calls == ["first"]
    finally:
        await engine.dispose()
