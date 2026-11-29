from collections import deque
from time import monotonic

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.config import get_settings


class ApiBoundary:
    def __init__(self, app):
        self.app = app
        self.logins = deque()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        settings = get_settings()

        async def protected_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message["headers"]) + [
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                ]
                if settings.app_env == "production":
                    message["headers"].append((b"strict-transport-security", b"max-age=31536000"))
            await send(message)

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, protected_send)

        if scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            internal = scope["path"].startswith("/api/v1/whatsapp/internal/")
            if not internal and settings.app_env == "production":
                if headers.get("origin") != settings.frontend_url or headers.get("x-ofertabot-request") != "1":
                    return await reject(403, "Origem não autorizada.")
            if scope["path"].rstrip("/") == "/api/v1/auth/login":
                now = monotonic()
                while self.logins and self.logins[0] <= now - 60:
                    self.logins.popleft()
                if len(self.logins) >= 30:
                    return await reject(429, "Aguarde um minuto antes de tentar novamente.")
                self.logins.append(now)
            # Bound the actual stream even when Content-Length is absent.
            body = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                chunk = event.get("body", b"")
                if len(body) + len(chunk) > 5 * 1024 * 1024:
                    return await reject(413, "Arquivo ou solicitação acima de 5 MB.")
                body.extend(chunk)
                if not event.get("more_body"):
                    break
            payload = bytes(body)
            async def replay():
                nonlocal payload
                if payload is None:
                    return await receive()
                value, payload = payload, None
                return {"type": "http.request", "body": value, "more_body": False}
            return await self.app(scope, replay, protected_send)
        return await self.app(scope, receive, protected_send)
