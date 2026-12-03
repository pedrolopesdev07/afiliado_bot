import asyncio

from celery import Celery
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.services.automation import scan_due_rules
from app.services.infrastructure import lock
from app.services.whatsapp import process_queue

settings = get_settings()
celery = Celery("ofertabot", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.beat_schedule = {
    "automation-scan": {
        "task": "app.worker.automation_tick",
        "schedule": 60.0,
        "options": {"expires": 60},
    },
    "whatsapp-delivery": {
        "task": "app.worker.whatsapp_tick",
        "schedule": 60.0,
        "options": {"expires": 60},
    },
}
celery.conf.worker_prefetch_multiplier = 1
celery.conf.timezone = "America/Sao_Paulo"


async def legacy_tick(operation):
    try:
        async with engine.begin() as fence:
            if not await lock(fence):
                return
            if await fence.scalar(text("SELECT EXISTS(SELECT FROM ofertabot_infra.nodes)")):
                return
            async with SessionLocal() as session:
                return await operation(session)
    finally:
        # Celery invokes asyncio.run for every task. Connections created by
        # asyncpg belong to that task's event loop and cannot be pooled for
        # the next one, which receives a new loop.
        await engine.dispose()


@celery.task(name="app.worker.automation_tick", ignore_result=True)
def automation_tick():
    return asyncio.run(legacy_tick(scan_due_rules))


@celery.task(name="app.worker.whatsapp_tick", ignore_result=True)
def whatsapp_tick():
    return asyncio.run(legacy_tick(process_queue))
