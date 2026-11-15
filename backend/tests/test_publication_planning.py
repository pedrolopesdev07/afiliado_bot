from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.services.publication_planning import (
    RHYTHM_PRESETS,
    PublicationPlan,
    PublicationPolicy,
    RhythmProfile,
    queue_order_key,
    resolve_plan,
    validate_rhythm_profiles,
)


def test_reject_duplicate_rhythm_settings_and_names():
    balanced = RHYTHM_PRESETS[1].model_dump()
    with pytest.raises(ValueError, match="configurações iguais"):
        validate_rhythm_profiles([RhythmProfile(**{**balanced, "name": "Copy", "weekdays": [4, 3, 2, 1, 0]})])
    unique = RhythmProfile(**{**balanced, "name": "Weekend", "min": 46})
    validate_rhythm_profiles([unique])
    with pytest.raises(ValueError, match="nome único"):
        validate_rhythm_profiles([unique, RhythmProfile(**{**unique.model_dump(), "name": "weekend", "min": 47})])
    with pytest.raises(ValueError, match="configurações iguais"):
        validate_rhythm_profiles([unique, unique.model_copy(update={"name": "Copy"})])
    all_day = unique.model_copy(update={"all_day": True})
    with pytest.raises(ValueError, match="configurações iguais"):
        validate_rhythm_profiles([all_day, all_day.model_copy(update={"name": "Copy", "start": 600})])


def test_legacy_hidden_presets_are_ignored_and_duplicates_remain_readable():
    policy = PublicationPolicy(hidden_rhythm_presets=["Equilibrado"], rhythm_profiles=[RHYTHM_PRESETS[1]])
    assert PublicationPolicy.model_validate_json(policy.model_dump_json()) == policy
    assert "hidden_rhythm_presets" not in policy.model_dump()


def test_next_weekday_uses_brasilia_and_is_one_time():
    # Monday, 08:00 in Brasilia; the next Monday 09:00 is today.
    now = datetime(2026, 9, 14, 11, tzinfo=UTC)
    scheduled, expires = resolve_plan(PublicationPlan(mode="weekday", weekday=0, minute_of_day=540), now)
    assert scheduled == datetime(2026, 9, 14, 12, tzinfo=UTC)
    assert expires is None
    scheduled, _ = resolve_plan(PublicationPlan(mode="weekday", weekday=0, minute_of_day=480), now)
    assert scheduled == datetime(2026, 9, 21, 11, tzinfo=UTC)


def test_schedule_requires_timezone_future_date_and_consistent_expiry():
    now = datetime(2026, 9, 14, 11, tzinfo=UTC)
    with pytest.raises(ValidationError):
        PublicationPlan(mode="date", scheduled_for="2026-09-15T09:00")
    with pytest.raises(ValueError):
        resolve_plan(PublicationPlan(mode="date", scheduled_for="2026-09-13T09:00-03:00"), now)
    with pytest.raises(ValueError):
        resolve_plan(PublicationPlan(mode="date", scheduled_for="2026-09-15T09:00-03:00",
                                     expires_at="2026-09-15T08:00-03:00"), now)
    with pytest.raises(ValidationError):
        PublicationPlan(mode="weekday")


def test_weekday_policy_cannot_be_empty_or_out_of_range():
    for days in ([], [7], [-1]):
        with pytest.raises(ValidationError):
            PublicationPolicy(allowed_weekdays=days)
    assert PublicationPolicy(allowed_weekdays=[2, 0, 2]).allowed_weekdays == [0, 2]


def test_queue_order_defaults_and_validates():
    assert PublicationPolicy().queue_order == "fifo"
    for order in ("random", "price_asc", "price_desc", "masculine", "feminine"):
        assert PublicationPolicy(queue_order=order).queue_order == order
    with pytest.raises(ValidationError):
        PublicationPolicy(queue_order="unknown")


def test_queue_order_keys_prioritize_prices_gender_and_stable_randomness():
    assert queue_order_key("price_asc", Decimal("10"), "Produto", "1") < queue_order_key(
        "price_asc", Decimal("20"), "Produto", "2"
    )
    assert queue_order_key("price_desc", Decimal("20"), "Produto", "1") < queue_order_key(
        "price_desc", Decimal("10"), "Produto", "2"
    )
    assert queue_order_key("masculine", Decimal("10"), "Camisa masculina", "1") < queue_order_key(
        "masculine", Decimal("10"), "Bolsa", "2"
    )
    assert queue_order_key("feminine", Decimal("10"), "Calçado", "1", "Moda feminina") < queue_order_key(
        "feminine", Decimal("10"), "Calçado", "2"
    )
    assert queue_order_key("random", None, "", "same") == queue_order_key(
        "random", None, "", "same"
    )


def test_custom_rhythm_profiles_roundtrip_and_validation():
    profile = dict(name=" Weekend ", min=15, max=45, hour=10, day=50,
                   start=480, end=1200, weekdays=[6, 5, 5], repeat=30)
    policy = PublicationPolicy(rhythm_profiles=[profile])
    restored = PublicationPolicy.model_validate_json(policy.model_dump_json())
    assert restored.rhythm_profiles[0].name == "Weekend"
    assert restored.rhythm_profiles[0].weekdays == [5, 6]
    for changes in ({"max": 1}, {"name": " "}, {"weekdays": [7]}, {"hour": 61}, {"end": 480}):
        with pytest.raises(ValidationError):
            PublicationPolicy(rhythm_profiles=[{**profile, **changes}])
    with pytest.raises(ValidationError):
        PublicationPolicy(rhythm_profiles=[profile] * 21)


def test_reshuffle_changes_order_but_remains_stable_with_saved_seed():
    ids = [f"item-{n}" for n in range(30)]
    def ordered(seed):
        return sorted(ids, key=lambda identity: queue_order_key("random", None, "", identity, seed=seed))
    assert ordered("first") == ordered("first")
    assert ordered("first") != ordered("second")
