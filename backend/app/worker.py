import asyncio

from celery import Celery

from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.services.automation import scan_due_rules
from app.services.instagram import process_replies, refresh_accounts
from app.services.whatsapp import process_queue

settings = get_settings()
celery = Celery("ofertabot", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.beat_schedule = {
    "instagram-replies": {"task": "app.worker.instagram_tick", "schedule": 15.0, "options": {"expires": 60}},
    "instagram-refresh": {"task": "app.worker.instagram_refresh", "schedule": 3600.0, "options": {"expires": 3600}},
    "automation-scan": {"task": "app.worker.automation_tick", "schedule": 60.0, "options": {"expires": 60}},
    "whatsapp-delivery": {"task": "app.worker.whatsapp_tick", "schedule": 60.0, "options": {"expires": 60}},
}
celery.conf.worker_prefetch_multiplier = 1
celery.conf.timezone = "America/Sao_Paulo"


async def tick():
    try:
        async with SessionLocal() as session:
            return await scan_due_rules(session)
    finally:
        # Celery invokes asyncio.run for every task. Connections created by
        # asyncpg belong to that task's event loop and cannot be pooled for
        # the next one, which receives a new loop.
        await engine.dispose()


@celery.task(name="app.worker.automation_tick", ignore_result=True)
def automation_tick():
    return asyncio.run(tick())


async def whatsapp_run():
    try:
        async with SessionLocal() as session:
            return await process_queue(session)
    finally:
        await engine.dispose()


@celery.task(name="app.worker.whatsapp_tick", ignore_result=True)
def whatsapp_tick():
    return asyncio.run(whatsapp_run())


async def instagram_run(refresh=False):
    try:
        async with SessionLocal() as session:
            return await refresh_accounts(session) if refresh else await process_replies(session)
    finally:
        await engine.dispose()


@celery.task(name="app.worker.instagram_tick", ignore_result=True)
def instagram_tick():
    return asyncio.run(instagram_run())


@celery.task(name="app.worker.instagram_refresh", ignore_result=True)
def instagram_refresh():
    return asyncio.run(instagram_run(refresh=True))
