from __future__ import annotations

from fastapi import APIRouter

from app.api import chat, exports, sessions, upload, versions
from app.dependencies import get_services

api_router = APIRouter(prefix="/api")
api_router.include_router(sessions.router, tags=["sessions"])
api_router.include_router(upload.router, tags=["upload"])
api_router.include_router(chat.router, tags=["chat"])
api_router.include_router(versions.router, tags=["versions"])
api_router.include_router(exports.router, tags=["exports"])


@api_router.get("/health", tags=["health"])
def health() -> dict:
    services = get_services()
    return {
        "ok": True,
        "llm": services.llm is not None,
        "sandbox": services.sandbox.snapshot() if services.sandbox else {"available": False},
    }


@api_router.get("/health/keys", tags=["health"])
def health_keys() -> dict:
    services = get_services()
    if services.key_pool is None:
        return {"total": 0, "active": 0, "dead": 0, "keys": []}
    return services.key_pool.snapshot()
