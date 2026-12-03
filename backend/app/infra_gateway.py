"""Stable HTTP route for business endpoints. Origins are set on the gateway host."""

import json
import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text

from app.db.session import engine

FIXED = "http://backend:8000"
REQUEST_HEADERS = ("accept", "content-type", "cookie", "origin", "x-ofertabot-request")
RESPONSE_HEADERS = {
    "content-type",
    "cache-control",
    "content-disposition",
    "set-cookie",
    "x-content-type-options",
    "referrer-policy",
    "content-security-policy",
    "strict-transport-security",
}


def configured_origins():
    origins = json.loads(os.getenv("INFRA_API_ORIGINS", "{}"))
    if not isinstance(origins, dict):
        raise ValueError("INFRA_API_ORIGINS precisa ser um objeto")
    for origin in origins.values():
        url = urlsplit(origin)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in ("", "/")
        ):
            raise ValueError("Origem HTTPS inválida")
    return {key: value.rstrip("/") for key, value in origins.items()}


@asynccontextmanager
async def lifespan(app):
    app.state.origins = configured_origins()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60, connect=4), follow_redirects=False
    ) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.api_route(
    "/api/v1/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
)
async def forward(path: str, request: Request):
    if path.startswith("whatsapp/internal/"):
        return JSONResponse({"detail": "Rota privada"}, status_code=404)
    origin = FIXED
    if request.app.state.origins and path.split("/", 1)[0] not in {"auth", "infrastructure"}:
        try:
            async with engine.connect() as db:
                active = await db.scalar(
                    text("""SELECT active FROM ofertabot_infra.control
                    WHERE NOT maintenance AND heartbeat>now()-interval '45 seconds'""")
                )
        except Exception:
            active = None
        origin = request.app.state.origins.get(active)
        if not origin:
            return JSONResponse({"detail": "Nenhum servidor disponível"}, status_code=503)
    client = request.app.state.client
    # Preserve escaping and never replay a write on a second server.
    url = httpx.URL(origin).copy_with(
        raw_path=request.scope["raw_path"]
        + (b"?" + request.scope["query_string"] if request.scope["query_string"] else b"")
    )
    upstream = httpx.Request(
        request.method,
        url,
        headers={k: request.headers[k] for k in REQUEST_HEADERS if k in request.headers},
        content=request.stream(),
    )
    try:
        response = await client.send(upstream, stream=True)
    except httpx.HTTPError:
        return JSONResponse({"detail": "Servidor indisponível"}, status_code=503)

    async def body():
        try:
            async for block in response.aiter_bytes():
                yield block
        finally:
            await response.aclose()

    result = StreamingResponse(body(), status_code=response.status_code)
    result.raw_headers.extend(
        (k.lower(), v) for k, v in response.headers.raw if k.decode().lower() in RESPONSE_HEADERS
    )
    return result
