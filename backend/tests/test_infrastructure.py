from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import infrastructure as infra
from app.services.cloud_providers import InstaBox, Oracle

NOW = datetime(2026, 11, 30, 14, tzinfo=UTC)


def node(**kw):
    return SimpleNamespace(
        **(
            dict(
                monthly_minutes=None,
                reserve_minutes=5,
                provider="oracle",
                enabled=True,
                ready=True,
                heartbeat=NOW,
                deadline=None,
            )
            | kw
        )
    )


@pytest.mark.parametrize(
    "hour,minute,expected", [(10, 59, False), (11, 0, True), (0, 59, True), (1, 0, False)]
)
def test_window(hour, minute, expected, monkeypatch):
    for key in ("INFRA_START", "INFRA_END", "INFRA_TIMEZONE", "INFRA_24H", "INFRA_DAYS"):
        monkeypatch.delenv(key, raising=False)
    assert infra.in_window(NOW.replace(hour=hour, minute=minute)) == expected


@pytest.mark.parametrize(
    "changes",
    [
        dict(ready=False),
        dict(heartbeat=None),
        dict(heartbeat=NOW - timedelta(seconds=46)),
        dict(enabled=False),
        dict(deadline=NOW + timedelta(minutes=4)),
    ],
)
def test_unavailable(changes):
    assert not infra.eligible(node(**changes), NOW)


def test_free_confirmation_and_margin():
    n = node(
        provider="instabox",
        free_verified=True,
        power_state="RUNNING",
        provider_seen=NOW,
        provider_deadline=NOW + timedelta(minutes=6),
    )
    assert infra.eligible(n, NOW)
    n.provider_deadline -= timedelta(minutes=1)
    assert not infra.eligible(n, NOW)
    n.provider_deadline += timedelta(hours=1)
    n.free_verified = False
    assert not infra.eligible(n, NOW)


@pytest.mark.asyncio
async def test_adapters_refuse_unknown_cost(monkeypatch):
    monkeypatch.setenv("INSTABOX_MACHINE_ID", "unit")
    machine = InstaBox()
    machine.request = AsyncMock(return_value={"id": "unit", "state": "stopped"})
    with pytest.raises(ValueError):
        await machine.power("start", "key")
    machine.request.assert_awaited_once_with("GET")
    with pytest.raises(ValueError):
        await Oracle.power(None, "start", "key")


@pytest.mark.asyncio
async def test_db_failure(monkeypatch):
    class BadEngine:
        def connect(self):
            raise RuntimeError

    monkeypatch.setattr(infra, "engine", BadEngine())
    assert not await infra.readiness()


def test_protected_controls():
    with TestClient(app) as client:
        assert client.get("/api/v1/infrastructure").status_code == 401
        assert (
            client.put("/api/v1/infrastructure/maintenance", json={"enabled": False}).status_code
            == 401
        )
        assert client.get("/metrics").status_code == 401


def test_monthly_limit_keeps_only_already_reserved_minute():
    row = node(monthly_minutes=100, reserve_minutes=5, used_minutes=95, last_slot=None)
    assert not infra.eligible(row, NOW)
    row.last_slot = int(NOW.timestamp() // 60)
    assert infra.eligible(row, NOW)


@pytest.mark.asyncio
async def test_free_machine_uses_official_start(monkeypatch):
    monkeypatch.setenv("INSTABOX_MACHINE_ID", "free-1")
    machine = InstaBox()
    machine.request = AsyncMock(
        side_effect=[{"id": "free-1", "state": "stopped", "free": True}, {"accepted": True}]
    )
    await machine.power("start", "unique-command")
    assert machine.request.await_args.args == ("POST", "/start", "unique-command")


@pytest.mark.asyncio
async def test_broker_failure(monkeypatch):
    from unittest.mock import MagicMock

    db = MagicMock()
    db.connect.return_value.__aenter__.return_value.execute = AsyncMock()
    monkeypatch.setattr(infra, "engine", db)
    monkeypatch.setattr(infra, "broker_ready", AsyncMock(side_effect=ConnectionError))
    assert not await infra.readiness()
