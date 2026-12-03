import httpx
from fastapi.testclient import TestClient

from app import infra_gateway as gateway


def test_routing_preserves_requests_and_separates_sessions():
    seen = []

    async def backend(request):
        seen.append((request.url.host, request.headers.get("cookie"), await request.aread()))
        return httpx.Response(200, headers={"Set-Cookie":"private=example; HttpOnly"}, content=b"ok")

    with TestClient(gateway.app) as client:
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(backend))
        gateway.app.state.client = upstream
        response = client.post("/api/v1/auth/login",content=b"login data")
        assert response.content == b"ok"
        assert response.cookies.get("private") == "example"
        client.cookies.clear()
        assert client.get("/api/v1/auth/me").status_code == 200
        assert seen == [("backend",None,b"login data"),("backend",None,b"")]
        assert client.get("/api/v1/whatsapp/internal/secrets").status_code == 404
        client.portal.call(upstream.aclose)


def test_fail_closed_on_invalid_origin(monkeypatch):
    import pytest
    monkeypatch.setenv("INFRA_API_ORIGINS",'{"a":"http://bad.example"}')
    with pytest.raises(ValueError):
        gateway.configured_origins()

