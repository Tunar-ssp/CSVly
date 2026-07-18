from __future__ import annotations

import io
import urllib.parse

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.dependencies import get_services
from app.errors import NoDataUploadedError
from app.versioning import script_export

router = APIRouter()


def _attachment_headers(filename: str) -> dict[str, str]:
    quoted = urllib.parse.quote(filename)
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"}


def _stem(name: str | None) -> str:
    if not name:
        return "data"
    return name.rsplit(".", 1)[0]


@router.get("/sessions/{session_id}/export/csv")
def export_csv(session_id: str, version: int | None = None) -> StreamingResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()
    df = services.version_manager.load_version(session, version)
    buffer = io.BytesIO()
    df.write_csv(buffer)
    buffer.seek(0)
    v = session.current_version if version is None else version
    filename = f"{_stem(session.filename)}_v{v}.csv"
    return StreamingResponse(buffer, media_type="text/csv", headers=_attachment_headers(filename))


@router.get("/sessions/{session_id}/export/script")
def export_script(session_id: str) -> StreamingResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if not session.has_data:
        raise NoDataUploadedError()
    meta = services.profiles.load_meta(session_id)
    events = services.events.list(session_id)
    script = script_export.generate(session, events, meta, services.registry)
    filename = f"{_stem(session.filename)}_pipeline.py"
    return StreamingResponse(
        io.BytesIO(script.encode("utf-8")),
        media_type="text/x-python",
        headers=_attachment_headers(filename),
    )
