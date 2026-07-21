from __future__ import annotations

import contextlib

from fastapi import APIRouter

from app.api.schemas.common import OkResponse
from app.api.schemas.session import (
    CreateSessionRequest,
    MessageResponse,
    SessionDetailResponse,
    SessionResponse,
    VersionInfo,
)
from app.dependencies import get_services
from app.errors import NoDataUploadedError
from app.sessions.files import SessionFiles
from app.sessions.models import Session

router = APIRouter()


def _to_response(session: Session, title: str | None = None) -> SessionResponse:
    return SessionResponse(
        id=session.id,
        language=session.language,
        created_at=session.created_at,
        filename=session.filename,
        current_version=session.current_version,
        has_data=session.has_data,
        title=(title or "")[:120] or None,
    )


@router.post("/sessions", response_model=SessionResponse)
def create_session(body: CreateSessionRequest) -> SessionResponse:
    services = get_services()
    session = services.sessions.create(Session(language=body.language))
    return _to_response(session)


@router.get("/sessions", response_model=list[SessionResponse])
def list_sessions() -> list[SessionResponse]:
    services = get_services()
    titles = services.messages.first_user_texts()
    return [_to_response(s, titles.get(s.id)) for s in services.sessions.list()]


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
def get_session(session_id: str) -> SessionDetailResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    detail = SessionDetailResponse(**_to_response(session).model_dump())
    if session.has_data:
        with contextlib.suppress(NoDataUploadedError):
            detail.profile = services.profiles.get(session)
        detail.versions = [
            VersionInfo(
                version=e.version,
                parent_version=e.parent_version,
                kind=e.kind.value,
                summary_key=e.summary_key,
                summary_params=e.summary_params,
                row_count=e.row_count_after,
                col_count=e.col_count_after,
                created_at=e.created_at,
            )
            for e in services.events.list(session_id)
        ]
    detail.messages = [
        MessageResponse(
            id=m.id,
            role=m.role.value,
            content=m.content,
            created_at=m.created_at,
            code=m.code,
            chart=m.chart,
            meta=m.meta,
        )
        for m in services.messages.list(session_id)
    ]
    return detail


@router.delete("/sessions/{session_id}", response_model=OkResponse)
def delete_session(session_id: str) -> OkResponse:
    services = get_services()
    services.sessions.get(session_id)  # 404 when missing
    services.sessions.delete(session_id)
    services.confirmations.cancel_all(session_id)
    services.bus.drop_session(session_id)
    SessionFiles(services.settings.data_dir, session_id).destroy()
    return OkResponse()
