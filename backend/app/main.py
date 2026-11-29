import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import router
from app.core.config import get_settings
from app.core.http import ApiBoundary
from app.services.telegram import TelegramError

settings = get_settings()
api = FastAPI(title="Telegram Offers API", version="0.1.0", openapi_url=None if settings.app_env == "production" else "/openapi.json")


@api.get("/health")
async def health():
    return {"status": "ok"}


@api.exception_handler(TelegramError)
async def telegram_error(_: Request, exc: TelegramError):
    return JSONResponse(
        status_code=400,
        content={"error": {"code": "TELEGRAM_ERROR", "message": str(exc), "details": None}},
    )


@api.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    logging.error("unhandled_error type=%s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": "Erro interno.", "details": None}},
    )


api.include_router(router, prefix="/api/v1")

# Keep CORS outermost so even uncaught 500 responses remain readable by the browser.
app = CORSMiddleware(
    app=ApiBoundary(api),
    allow_origins=[settings.frontend_url],
    allow_origin_regex=(
        r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?"
        if settings.app_env == "development" else None
    ),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-OfertaBot-Request"],
)
