import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select

from app.api.deps import current_user
from app.core.config import get_settings
from app.db.base import ScanRun, ScanStatus, SystemEvent
from app.db.session import get_session
from app.services.task_maintenance import inspect_tasks

router = APIRouter(prefix="/maintenance", tags=["Manutenção"])


async def run(clean=False):
    try:
        async with Redis.from_url(get_settings().redis_url, socket_timeout=5, socket_connect_timeout=5) as client:
            return await inspect_tasks(client, clean)
    except RedisError as exc:
        raise HTTPException(503, "Não foi possível consultar a fila de tarefas.") from exc


@router.get("/periodic-tasks")
async def status(user=Depends(current_user)):
    return await run()


@router.post("/periodic-tasks/compact")
async def compact(user=Depends(current_user)):
    return await run(clean=True)


def old_history(owner_id):
    cutoff = datetime.now(UTC) - timedelta(days=30)
    return (
        (SystemEvent, SystemEvent.created_at, (SystemEvent.user_id == owner_id, SystemEvent.created_at < cutoff, SystemEvent.severity == "info")),
        (ScanRun, ScanRun.finished_at, (ScanRun.user_id == owner_id, ScanRun.finished_at < cutoff, ScanRun.status == ScanStatus.completed)),
    )


@router.get("/history")
async def history_preview(user=Depends(current_user), session=Depends(get_session)):
    count = 0
    for model, _, filters in old_history(user.id):
        count += await session.scalar(select(func.count()).select_from(model).where(*filters))
    return {"eligible": count}


@router.post("/history/compact")
async def compact_history(user=Depends(current_user), session=Depends(get_session)):
    removed = 0
    for model, date, filters in old_history(user.id):
        batch = select(model.id).where(*filters).order_by(date, model.id).limit(1000)
        result = await session.execute(delete(model).where(model.id.in_(batch)).execution_options(synchronize_session=False))
        removed += result.rowcount
    await session.commit()
    logging.info("owner_history_cleanup removed=%d", removed)
    return {"removed": removed}
