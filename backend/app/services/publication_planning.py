"""Publication preferences and one-time scheduling in Brasilia time."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import select

from app.db.base import PublicationQueue, QueueStatus


class RhythmProfile(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    min: int = Field(ge=1, le=1440)
    max: int = Field(ge=1, le=1440)
    hour: int = Field(ge=1, le=60)
    day: int = Field(ge=0, le=1000)
    start: int = Field(ge=0, le=1439)
    end: int = Field(ge=0, le=1439)
    weekdays: list[int] = Field(min_length=1, max_length=7)
    repeat: int = Field(ge=0, le=365)
    all_day: bool = False

    @model_validator(mode="after")
    def valid_profile(self):
        self.name = self.name.strip()
        if not self.name or self.max < self.min:
            raise ValueError("Informe um nome e intervalos válidos para o modo.")
        if not self.all_day and self.start == self.end:
            raise ValueError("Informe horários diferentes para o modo.")
        if any(day < 0 or day > 6 for day in self.weekdays):
            raise ValueError("Escolha dias da semana válidos.")
        self.weekdays = sorted(set(self.weekdays))
        return self


RHYTHM_PRESETS = [
    RhythmProfile(name="Agressivo", min=15, max=45, hour=20, day=100, start=420, end=1380, weekdays=[0, 1, 2, 3, 4, 5], repeat=14),
    RhythmProfile(name="Equilibrado", min=45, max=120, hour=10, day=50, start=480, end=1260, weekdays=[0, 1, 2, 3, 4], repeat=30),
    RhythmProfile(name="Conservador", min=120, max=360, hour=5, day=20, start=540, end=1080, weekdays=[0, 1, 2, 3], repeat=60),
]


def validate_rhythm_profiles(profiles: list[RhythmProfile]):
    seen = []
    names = set()
    for profile in [*RHYTHM_PRESETS, *profiles]:
        values = profile.model_dump(exclude={"name"})
        if profile.all_day:
            values.pop("start")
            values.pop("end")
        if values in seen:
            raise ValueError(f"O modo {profile.name} tem configurações iguais a um modo existente. Apague o duplicado antes de salvar.")
        if profile.name.casefold() in names:
            raise ValueError("Cada modo deve ter um nome único.")
        seen.append(values)
        names.add(profile.name.casefold())


class PublicationPolicy(BaseModel):
    rhythm_profiles: list[RhythmProfile] = Field(default_factory=list, max_length=20)
    bot_id: UUID | None = None
    destination_ids: list[UUID] = Field(default_factory=list, max_length=20)
    preferred_marketplace: Literal["none", "shopee", "mercado_livre"] = "none"
    allowed_weekdays: list[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    daily_limit: int = Field(default=0, ge=0, le=1000)
    max_queue_age_hours: int = Field(default=0, ge=0, le=8760)

    @model_validator(mode="after")
    def valid_days(self):
        if any(day < 0 or day > 6 for day in self.allowed_weekdays):
            raise ValueError("Escolha dias da semana válidos.")
        self.allowed_weekdays = sorted(set(self.allowed_weekdays))
        self.destination_ids = list(dict.fromkeys(self.destination_ids))
        if self.destination_ids and not self.bot_id:
            raise ValueError("Escolha o bot dos grupos selecionados.")
        return self


class PublicationPlan(BaseModel):
    mode: Literal["queue", "date", "weekday"] = "queue"
    scheduled_for: AwareDatetime | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    minute_of_day: int = Field(default=540, ge=0, le=1439)
    expires_at: AwareDatetime | None = None
    priority: int = Field(default=0, ge=0, le=100)

    @model_validator(mode="after")
    def required_schedule(self):
        if self.mode == "date" and self.scheduled_for is None:
            raise ValueError("Informe a data e o horário da publicação.")
        if self.mode == "weekday" and self.weekday is None:
            raise ValueError("Escolha o dia da semana.")
        return self


def resolve_plan(plan: PublicationPlan, now: datetime | None = None):
    now = now or datetime.now(UTC)
    scheduled = None
    if plan.mode == "date":
        scheduled = plan.scheduled_for.astimezone(UTC)
        if scheduled <= now:
            raise ValueError("Escolha uma data futura para publicar.")
    elif plan.mode == "weekday":
        local = now.astimezone(ZoneInfo("America/Sao_Paulo"))
        scheduled = (local + timedelta(days=(plan.weekday - local.weekday()) % 7)).replace(
            hour=plan.minute_of_day // 60, minute=plan.minute_of_day % 60, second=0, microsecond=0,
        )
        if scheduled <= local:
            scheduled += timedelta(days=7)
        scheduled = scheduled.astimezone(UTC)
    expires = plan.expires_at.astimezone(UTC) if plan.expires_at else None
    if expires and expires <= (scheduled or now):
        raise ValueError("O prazo de retirada deve ser posterior ao agendamento.")
    return scheduled, expires


async def plan_candidate_queue(session, candidate_id, plan: PublicationPlan | None):
    if plan is None:
        return
    scheduled, expires = resolve_plan(plan)
    rows = (await session.scalars(select(PublicationQueue).where(
        PublicationQueue.candidate_id == candidate_id,
        PublicationQueue.status == QueueStatus.pending,
    ).with_for_update())).all()
    for row in rows:
        row.scheduled_for, row.expires_at, row.priority = scheduled, expires, plan.priority
        row.available_at = scheduled or datetime.now(UTC)
