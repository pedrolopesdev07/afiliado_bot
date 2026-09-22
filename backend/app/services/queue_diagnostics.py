"""Read-only queue diagnostics. Never sends messages or probes Telegram."""
from datetime import UTC, datetime, timedelta
from random import Random
from zoneinfo import ZoneInfo

from app.services.publication_planning import random_slot


def aware(value):
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def diagnose(q, settings, policy, bot, dest, history, product, now=None):
    now = now or datetime.now(UTC)
    local = now.astimezone(ZoneInfo("America/Sao_Paulo"))
    if q.status == "processing":
        locked = aware(getattr(q, "locked_at", None))
        return {"delay_reason": "delivery_unknown" if locked and now >= locked + timedelta(minutes=5) else "sending", "eligible_at": None}
    if q.status != "pending":
        return {"delay_reason": None, "eligible_at": None}
    reason, eligible = None, None
    if (q.expires_at and aware(q.expires_at) <= now) or (policy.max_queue_age_hours and
            aware(q.created_at) + timedelta(hours=policy.max_queue_age_hours) <= now):
        reason = "expired"
    elif not bot.active or not dest.active or not dest.bot_can_post:
        reason = "destination"
    elif not settings or not settings.enabled or getattr(settings, "scheduled_send_enabled", False):
        reason = "paused"
    elif q.scheduled_for and aware(q.scheduled_for) > now:
        reason, eligible = "scheduled", aware(q.scheduled_for)
    elif aware(q.available_at) > now:
        reason, eligible = "retry", aware(q.available_at)
    elif local.weekday() not in policy.allowed_weekdays:
        reason = "weekday"
    elif not settings.run_all_day and not (
        settings.allowed_start_minute <= local.hour * 60 + local.minute < settings.allowed_end_minute
        if settings.allowed_start_minute <= settings.allowed_end_minute else
        local.hour * 60 + local.minute >= settings.allowed_start_minute or
        local.hour * 60 + local.minute < settings.allowed_end_minute
    ):
        reason = "hours"
    else:
        group_posts = [h for h in history if h.destination_id == q.destination_id]
        last = max((aware(h.sent_at) for h in group_posts), default=None)
        slot = random_slot(policy, q.destination_id, now, last, aware(q.created_at), settings)
        if slot and slot > now:
            reason, eligible = "rhythm", slot
        if last:
            interval = Random(f"{q.destination_id}:{last.isoformat()}").randint(
                settings.minimum_interval_minutes, max(settings.minimum_interval_minutes, settings.maximum_interval_minutes))
            if last + timedelta(minutes=interval) > now:
                reason, eligible = "rhythm", max(last + timedelta(minutes=interval), eligible or now)
        bot_posts = [aware(h.sent_at) for h in history if h.bot_id == q.bot_id]
        hourly = sorted(t for t in bot_posts if t >= now - timedelta(hours=1))
        if reason is None and len(hourly) >= settings.hourly_limit:
            reason, eligible = "hourly", hourly[len(hourly) - settings.hourly_limit] + timedelta(hours=1)
        if reason is None and policy.daily_limit and sum(t >= local.replace(hour=0, minute=0, second=0, microsecond=0) for t in bot_posts) >= policy.daily_limit:
            reason = "daily"
        if reason is None and any(h.marketplace == product.marketplace and h.external_id == product.external_id and
                aware(h.sent_at) >= now - timedelta(days=settings.repeat_block_days) for h in group_posts):
            reason = "duplicate"
    return {"delay_reason": reason or "ready", "eligible_at": eligible}
