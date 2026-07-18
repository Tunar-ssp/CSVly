"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.config import get_settings
from app.dependencies import build_services, get_services, set_services
from app.errors import AppError
from app.logging_conf import new_request_id, setup_logging

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.debug)
    services = build_services(settings)
    set_services(services)
    if services.sandbox is not None:
        await services.sandbox.start()
    log.info(
        "started: %d gemini keys, sandbox=%s",
        len(settings.gemini_key_list),
        services.sandbox.available if services.sandbox else False,
    )
    yield
    if services.sandbox is not None:
        await services.sandbox.stop()
    services.db.close()


def create_app() -> FastAPI:
    app = FastAPI(title="DataSöhbət API", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        new_request_id()
        return await call_next(request)

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    app.include_router(api_router)
    return app


app = create_app()
