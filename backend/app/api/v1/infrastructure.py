from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.deps import current_user
from app.db.session import engine
from app.services.infrastructure import NODE_USAGE, event

router = APIRouter(prefix="/infrastructure", dependencies=[Depends(current_user)])


class Node(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    provider: Literal["oracle", "instabox", "google", "manual"]
    priority: int = Field(ge=1, le=1000)
    enabled: bool
    monthly_minutes: int | None = Field(default=None, ge=1, le=44640)
    reserve_minutes: int = Field(default=5, ge=1, le=120)


class Maintenance(BaseModel):
    enabled: bool


@router.get("")
async def overview():
    async with engine.connect() as db:
        control = (
            (
                await db.execute(
                    text("""SELECT maintenance, active, heartbeat, reason,
            coalesce(heartbeat > now()-interval '45 seconds', false) AS online FROM ofertabot_infra.control""")
                )
            )
            .mappings()
            .one()
        )
        nodes = (
            (await db.execute(text(NODE_USAGE + " ORDER BY n.priority,n.name"))).mappings().all()
        )
        events = (
            (
                await db.execute(
                    text("SELECT at,detail FROM ofertabot_infra.events ORDER BY id DESC LIMIT 50")
                )
            )
            .mappings()
            .all()
        )
    return dict(control=dict(control), nodes=list(map(dict, nodes)), events=list(map(dict, events)))


@router.put("/node")
async def configure_node(node: Node):
    async with engine.begin() as db:
        await db.execute(
            text("""INSERT INTO ofertabot_infra.nodes(name,provider,priority,enabled,monthly_minutes,reserve_minutes)
            VALUES (:name,:provider,:priority,:enabled,:monthly_minutes,:reserve_minutes) ON CONFLICT(name) DO UPDATE SET
            provider=excluded.provider, priority=excluded.priority, enabled=excluded.enabled,monthly_minutes=excluded.monthly_minutes,reserve_minutes=excluded.reserve_minutes"""),
            node.model_dump(),
        )
        await event(
            db,
            f"Configuração · {node.name} · prioridade {node.priority} · {'habilitado' if node.enabled else 'pausado'}",
        )
    return {"ok": True}


@router.put("/maintenance")
async def maintenance(value: Maintenance):
    async with engine.begin() as db:
        await db.execute(
            text("UPDATE ofertabot_infra.control SET maintenance=:enabled"), value.model_dump()
        )
        await event(db, "Manutenção ativada" if value.enabled else "Operação automática autorizada")
    return {"ok": True}
