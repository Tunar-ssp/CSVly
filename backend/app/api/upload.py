from __future__ import annotations

import logging
import shutil
from pathlib import Path

from fastapi import APIRouter, UploadFile
from pydantic import BaseModel

from app.dependencies import get_services
from app.errors import BadRequestError, FileTooLargeError, IngestionError
from app.ingestion.loader import LoadResult, NeedsSheetChoice, load_file
from app.ingestion.models import DataProfile
from app.ingestion.profiler import build_profile
from app.sessions.files import SessionFiles

log = logging.getLogger(__name__)
router = APIRouter()

CHUNK = 1024 * 1024


class UploadResponse(BaseModel):
    status: str  # "profiled" | "needs_sheet_choice"
    profile: DataProfile | None = None
    sheets: list[str] | None = None


class SheetChoiceRequest(BaseModel):
    sheet_name: str


@router.post("/sessions/{session_id}/upload", response_model=UploadResponse)
async def upload(session_id: str, file: UploadFile) -> UploadResponse:
    services = get_services()
    session = services.sessions.get(session_id)
    if not file.filename:
        raise BadRequestError(params={"reason": "missing filename"})

    files = SessionFiles(services.settings.data_dir, session_id)
    # replacing the dataset resets any previous state on disk
    files.destroy()
    files.root.mkdir(parents=True, exist_ok=True)

    extension = Path(file.filename).suffix.lower() or ".csv"
    target = files.original_path(extension)
    max_bytes = services.settings.max_upload_bytes
    written = 0
    with target.open("wb") as out:
        while chunk := await file.read(CHUNK):
            written += len(chunk)
            if written > max_bytes:
                out.close()
                target.unlink(missing_ok=True)
                raise FileTooLargeError(params={"max_mb": max_bytes // (1024 * 1024)})
            out.write(chunk)

    return await _ingest(session_id, target, file.filename, sheet=None)


@router.post("/sessions/{session_id}/upload/sheet", response_model=UploadResponse)
async def choose_sheet(session_id: str, body: SheetChoiceRequest) -> UploadResponse:
    services = get_services()
    services.sessions.get(session_id)
    files = SessionFiles(services.settings.data_dir, session_id)
    original = files.find_original()
    if original is None:
        raise IngestionError(params={"reason": "no uploaded file"})
    return await _ingest(session_id, original, original.name, sheet=body.sheet_name)


async def _ingest(session_id: str, path: Path, filename: str, sheet: str | None) -> UploadResponse:
    services = get_services()
    session = services.sessions.get(session_id)

    result = load_file(
        path, filename, sheet=sheet, infer_schema_rows=services.settings.infer_schema_rows
    )
    if isinstance(result, NeedsSheetChoice):
        return UploadResponse(status="needs_sheet_choice", sheets=result.sheets)

    assert isinstance(result, LoadResult)
    profile = build_profile(result.df, result.meta, result.warnings)

    # replacing the dataset restarts version history from v0
    services.events.delete_for_session(session_id)
    services.confirmations.cancel_all(session_id)
    session.current_version = 0
    services.profiles.save_meta(session_id, result.meta)
    await services.version_manager.record_upload(
        session, result.df, {"filename": filename, "rows": result.df.height}
    )
    services.profiles.put(session_id, 0, profile)
    session.filename = filename
    services.sessions.update(session)
    # a fresh dataset invalidates previous suggestions
    services.suggestion_cache.pop((session_id, 0), None)
    log.info("session %s: uploaded %s (%d x %d)", session_id[:8], filename, result.df.height, result.df.width)
    return UploadResponse(status="profiled", profile=profile)
