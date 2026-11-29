import httpx
import pyotp
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import User
from app.db.session import get_session
from app.main import api, app


@pytest.mark.asyncio
async def test_owner_login_mfa_logout_revocation_and_csrf(monkeypatch):
    settings = get_settings()
    origin = "https://painel.example.test"
    owner = "owner@example.org"
    monkeypatch.setattr(settings, "admin_email", owner)
    monkeypatch.setattr(settings, "admin_totp_secret", pyotp.random_base32())
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "frontend_url", origin)
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(User.__table__.create)
    async with sessions() as db:
        db.add_all([User(email=email, password_hash=hash_password("test-password")) for email in (owner, "other@example.org")])
        await db.commit()

    async def test_session():
        async with sessions() as db:
            yield db

    api.dependency_overrides[get_session] = test_session
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
            headers = {"origin": origin, "x-ofertabot-request": "1"}
            path = "/api/v1/auth/login"
            body = {"email": owner, "password": "test-password"}
            assert (await client.get("/api/v1/offers")).status_code == 401
            assert (await client.post(path, json=body)).status_code == 403
            assert (await client.post(path, headers=headers, json=body)).status_code == 401
            assert (await client.post(path, headers=headers, json={**body, "email": "other@example.org"})).status_code == 401
            body["code"] = pyotp.TOTP(settings.admin_totp_secret).now()
            login = await client.post(path, headers=headers, json=body)
            assert login.status_code == 200
            assert "httponly" in login.headers["set-cookie"].lower()
            assert "secure" in login.headers["set-cookie"].lower()
            token = client.cookies["access_token"]
            assert (await client.get("/api/v1/auth/me")).json()["email"] == owner
            assert (await client.post(path, headers=headers, json=body)).status_code == 401
            assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 204
            client.cookies.set("access_token", token)
            assert (await client.get("/api/v1/auth/me")).status_code == 401
            for _ in range(5):
                await client.post(path, headers=headers, json={**body, "password": "invalid"})
            assert (await client.post(path, headers=headers, json=body)).status_code == 429
    finally:
        api.dependency_overrides.pop(get_session)
        await engine.dispose()
