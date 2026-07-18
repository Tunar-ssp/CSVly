"""Session and chat message models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def now_utc() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid4().hex


class Language(StrEnum):
    AZ = "az"
    EN = "en"


class Session(BaseModel):
    id: str = Field(default_factory=new_id)
    language: Language = Language.AZ
    created_at: datetime = Field(default_factory=now_utc)
    filename: str | None = None
    current_version: int = 0
    has_data: bool = False


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"  # in-chat notices (version created, errors)


class ChatMessage(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    role: MessageRole
    content: str = ""
    created_at: datetime = Field(default_factory=now_utc)
    # Attachments rendered by the frontend
    code: str | None = None
    chart: dict[str, Any] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
