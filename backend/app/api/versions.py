from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas.session import VersionInfo
from app.dependencies import get_services
from app.errors import NoDataUploadedError

router = APIRouter()


@router.get("/sessions/{session_id}/versions", response_model=list[VersionInfo])
def list_versions(session_id: str) -> list[VersionInfo]:
    services = get_services()
    services.sessions.get(session_id)
    return [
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


_CELL_MAX = 100


@router.get("/sessions/{session_id}/rows")
def preview_rows(
    session_id: str, version: int | None = None, offset: int = 0, limit: int = 50
) -> dict:
    """First rows of a version, stringified for the data-preview table."""
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    df = services.version_manager.load_version(session, version)
    window = df.slice(offset, limit)

    def cell(v: object) -> str | None:
        if v is None:
            return None
        s = str(v)
        return s if len(s) <= _CELL_MAX else s[: _CELL_MAX - 1] + "…"

    return {
        "columns": window.columns,
        "dtypes": [str(t) for t in window.dtypes],
        "rows": [[cell(v) for v in row] for row in window.rows()],
        "total_rows": df.height,
        "offset": offset,
        "version": version if version is not None else session.current_version,
    }


@router.post("/sessions/{session_id}/versions/{version}/revert")
async def revert(session_id: str, version: int) -> dict:
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()
    services.confirmations.cancel_all(session_id)
    before = session.current_version
    event, df = await services.version_manager.revert(session, version)
    if event.version == before:
        return _version_payload(event, df)  # no-op: already there, nothing to announce
    return _publish_version(services, session, event, df)


@router.post("/sessions/{session_id}/undo")
async def undo(session_id: str) -> dict:
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()
    services.confirmations.cancel_all(session_id)
    before = session.current_version
    event, df = await services.version_manager.undo(session)
    if event.version == before:
        return _version_payload(event, df)
    return _publish_version(services, session, event, df)


def _version_payload(event, df) -> dict:
    return {
        "version": event.version,
        "parent_version": event.parent_version,
        "kind": event.kind.value,
        "summary_key": event.summary_key,
        "summary_params": event.summary_params,
        "row_count": df.height,
        "col_count": df.width,
    }


def _publish_version(services, session, event, df) -> dict:
    from app.agent.events import AgentEvent
    from app.sessions.models import ChatMessage, MessageRole, new_id

    payload = _version_payload(event, df)
    services.bus.publish(
        session.id, AgentEvent(type="version_created", turn_id=new_id(), payload=payload)
    )
    services.messages.add(
        ChatMessage(
            session_id=session.id,
            role=MessageRole.SYSTEM,
            content="",
            meta={"version_created": payload},
        )
    )
    return payload
