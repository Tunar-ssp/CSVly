from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.ingestion.models import DataProfile
from app.sessions.models import Language


class CreateSessionRequest(BaseModel):
    language: Language = Language.AZ


class SessionResponse(BaseModel):
    id: str
    language: Language
    created_at: datetime
    filename: str | None
    current_version: int
    has_data: bool
    # first user question, for history listings; falls back to filename client-side
    title: str | None = None


class VersionInfo(BaseModel):
    version: int
    parent_version: int
    kind: str
    summary_key: str
    summary_params: dict[str, Any] = Field(default_factory=dict)
    row_count: int
    col_count: int
    created_at: datetime


class MessageResponse(BaseModel):
    id: str
    role: str
    content: str
    created_at: datetime
    code: str | None = None
    chart: dict[str, Any] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class SessionDetailResponse(SessionResponse):
    profile: DataProfile | None = None
    versions: list[VersionInfo] = Field(default_factory=list)
    messages: list[MessageResponse] = Field(default_factory=list)
