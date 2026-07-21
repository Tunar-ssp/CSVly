from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from app.api.schemas.chat import SendMessageRequest, SendMessageResponse, SuggestionsResponse
from app.api.schemas.common import OkResponse
from app.dependencies import get_services
from app.errors import ActionNotFoundError, AppError, LLMError, NoDataUploadedError
from app.llm.prompts import suggestions as suggestions_prompt
from app.sessions.models import new_id
from app.streaming.sse import sse_stream

log = logging.getLogger(__name__)
router = APIRouter()


@router.post("/sessions/{session_id}/messages", response_model=SendMessageResponse)
async def send_message(session_id: str, body: SendMessageRequest) -> SendMessageResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if services.orchestrator is None:
        raise LLMError(message_key="error.llm_not_configured")

    profile = services.profiles.get(session) if session.has_data else None
    turn_id = new_id()

    async def run() -> None:
        try:
            await services.orchestrator.run_turn(session, profile, body.text, mode=body.mode)
        except Exception:
            log.exception("agent turn crashed")

    asyncio.get_running_loop().create_task(run())
    return SendMessageResponse(turn_id=turn_id)


@router.post("/sessions/{session_id}/stop", response_model=OkResponse)
async def stop_turn(session_id: str) -> OkResponse:
    services = get_services()
    services.sessions.get(session_id)
    if services.orchestrator is None or not services.orchestrator.stop_turn(session_id):
        raise ActionNotFoundError()
    return OkResponse()


@router.get("/sessions/{session_id}/stream")
async def stream(session_id: str, request: Request):
    services = get_services()
    services.sessions.get(session_id)  # 404 when missing
    raw_last_id = request.headers.get("Last-Event-ID") or request.query_params.get("last_event_id")
    last_id = int(raw_last_id) if raw_last_id and raw_last_id.isdigit() else None
    return EventSourceResponse(sse_stream(services.bus, session_id, last_id))


@router.post("/sessions/{session_id}/actions/{action_id}/confirm")
async def confirm_action(session_id: str, action_id: str) -> dict:
    services = get_services()
    session = services.sessions.get(session_id)
    if services.orchestrator is None:
        raise ActionNotFoundError()
    payload = await services.orchestrator.confirm_action(session, action_id)
    return payload


@router.post("/sessions/{session_id}/actions/{action_id}/cancel", response_model=OkResponse)
async def cancel_action(session_id: str, action_id: str) -> OkResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if services.orchestrator is None or not services.orchestrator.cancel_action(session, action_id):
        raise ActionNotFoundError()
    return OkResponse()


@router.get("/sessions/{session_id}/suggestions", response_model=SuggestionsResponse)
async def get_suggestions(session_id: str) -> SuggestionsResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()

    cache_key = (session_id, session.current_version)
    cached = services.suggestion_cache.get(cache_key)
    if cached:
        return SuggestionsResponse(suggestions=cached)

    language = session.language.value
    fallback = suggestions_prompt.FALLBACK.get(language, suggestions_prompt.FALLBACK["en"])
    if services.llm is None:
        return SuggestionsResponse(suggestions=fallback)

    profile = services.profiles.get(session)
    system, prompt = suggestions_prompt.build(profile, language)
    try:
        data = await services.llm.generate_json(system, prompt)
        items = data.get("suggestions") if isinstance(data, dict) else data
        suggestions = [str(s)[:80] for s in items if isinstance(s, str)][:5] if items else []
    except AppError as e:
        log.warning("suggestions failed: %s", e.message_key)
        suggestions = []
    if not suggestions:
        suggestions = fallback
    services.suggestion_cache[cache_key] = suggestions
    return SuggestionsResponse(suggestions=suggestions)
