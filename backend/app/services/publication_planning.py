"""Publication preferences and one-time scheduling in Brasilia time."""
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import select

from app.db.base import PublicationQueue, QueueStatus, WhatsAppPublication

QueueOrder = Literal["fifo", "random", "price_asc", "price_desc", "masculine", "feminine"]
_GENDER_TERMS = {
    "masculine": re.compile(r"\b(?:masculin[oa]s?|homens?|men|man)\b"),
    "feminine": re.compile(r"\b(?:feminin[oa]s?|mulheres?|women|woman|ladies)\b"),
}


def _normalized_product_text(title: str, category: str = "") -> str:
    value = unicodedata.normalize("NFKD", f"{title} {category}".casefold())
    return "".join(char for char in value if not unicodedata.combining(char))


def queue_order_key(order: QueueOrder, price: Decimal | None, title: str, identity, category: str = "", seed: str = ""):
    if order == "price_asc":
        return price if price is not None else Decimal("Infinity")
    if order == "price_desc":
        return -price if price is not None else Decimal("Infinity")
    if order in ("masculine", "feminine"):
        text = _normalized_product_text(title, category)
        return 0 if _GENDER_TERMS[order].search(text) else 1
    if order == "random":
        value = 2166136261
        for char in (f"{seed}:{identity}" if seed else str(identity)):
            value = ((value ^ ord(char)) * 16777619) & 0xFFFFFFFF
        return value
    return 0


class RhythmProfile(BaseModel):
    random_mode: Literal["interval", "hour", "day"] = "interval"
    random_posts: int = Field(default=1, ge=1, le=60)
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
    queue_order: QueueOrder = "fifo"
    queue_random_seed: str = Field(default="", max_length=64)
    random_mode: Literal["interval", "hour", "day"] = "interval"
    random_posts: int = Field(default=1, ge=1, le=60)
    typing_enabled: bool = False
    typing_random: bool = True
    typing_min_seconds: int = Field(default=2, ge=1, le=25)
    typing_max_seconds: int = Field(default=8, ge=1, le=25)
    rhythm_profiles: list[RhythmProfile] = Field(default_factory=list, max_length=20)
    bot_id: UUID | None = None
    destination_ids: list[UUID] = Field(default_factory=list, max_length=20)
    preferred_marketplace: Literal["none", "shopee", "mercado_livre", "aliexpress", "shein"] = "none"
    allowed_weekdays: list[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    daily_limit: int = Field(default=0, ge=0, le=1000)
    max_queue_age_hours: int = Field(default=0, ge=0, le=8760)

    @model_validator(mode="after")
    def valid_days(self):
        if self.typing_max_seconds < self.typing_min_seconds:
            raise ValueError("O delay máximo deve ser maior ou igual ao mínimo.")
        if any(day < 0 or day > 6 for day in self.allowed_weekdays):
            raise ValueError("Escolha dias da semana válidos.")
        self.allowed_weekdays = sorted(set(self.allowed_weekdays))
        self.destination_ids = list(dict.fromkeys(self.destination_ids))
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
    wa_rows = (await session.scalars(select(WhatsAppPublication).where(
        WhatsAppPublication.candidate_id == candidate_id,
        WhatsAppPublication.status == "pending",
    ).with_for_update())).all()
    for row in wa_rows:
        row.scheduled_for, row.expires_at, row.priority = scheduled or datetime.now(UTC), expires, plan.priority
    rows = (await session.scalars(select(PublicationQueue).where(
        PublicationQueue.candidate_id == candidate_id,
        PublicationQueue.status == QueueStatus.pending,
    ).with_for_update())).all()
    for row in rows:
        row.scheduled_for, row.expires_at, row.priority = scheduled, expires, plan.priority
        row.available_at = scheduled or datetime.now(UTC)


def random_slot(policy, destination_id, now, last=None, created=None, settings=None):
    """Stable slots per destination and period; polling never redraws a time."""
    if policy.random_mode == "interval":
        return None
    local = now.astimezone(ZoneInfo("America/Sao_Paulo"))
    start = local.replace(minute=0, second=0, microsecond=0)
    width = 60
    if policy.random_mode == "day":
        start = start.replace(hour=0)
        width = 1440
    for offset in (0, 1):
        period = start + timedelta(minutes=width * offset)
        rng = Random(f"{destination_id}:{period.isoformat()}:{policy.random_mode}:{policy.random_posts}")
        minutes = list(range(width))
        if settings and not settings.run_all_day:
            start_minute, end_minute = settings.allowed_start_minute, settings.allowed_end_minute
            minutes = [m for m in minutes if (
                start_minute <= (period.hour * 60 + m) % 1440 < end_minute
                if start_minute <= end_minute else
                (period.hour * 60 + m) % 1440 >= start_minute or (period.hour * 60 + m) % 1440 < end_minute)]
        for minute in sorted(rng.sample(minutes, min(len(minutes), policy.random_posts))):
            slot = period + timedelta(minutes=minute)
            if (last is None or slot > last) and (created is None or slot >= created):
                return slot
    return start + timedelta(minutes=width * 2)
