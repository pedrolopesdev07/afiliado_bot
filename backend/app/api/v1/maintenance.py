from fastapi import APIRouter, Depends, HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.api.deps import current_user
from app.core.config import get_settings
from app.db.base import User
from app.db.session import get_session
from app.services.task_maintenance import inspect_tasks

router = APIRouter(prefix="/maintenance", tags=["Manutenção"])


async def owner(user=Depends(current_user), session=Depends(get_session)):
    # The broker is shared by all accounts; restrict global maintenance to the
    # installation's first registered user until explicit admin roles exist.
    first = await session.scalar(select(User.id).order_by(User.created_at, User.id).limit(1))
    if user.id != first:
        raise HTTPException(403, "Manutenção disponível apenas para o responsável pela instalação.")
    return user


async def run(clean=False):
    try:
        async with Redis.from_url(get_settings().redis_url, socket_timeout=5, socket_connect_timeout=5) as client:
            return await inspect_tasks(client, clean)
    except RedisError as exc:
        raise HTTPException(503, "Não foi possível consultar a fila de tarefas.") from exc


@router.get("/periodic-tasks")
async def status(user=Depends(owner)):
    return await run()


@router.post("/periodic-tasks/compact")
async def compact(user=Depends(owner)):
    return await run(clean=True)
