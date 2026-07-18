from __future__ import annotations

from pydantic import BaseModel, Field


class SendMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


class SendMessageResponse(BaseModel):
    turn_id: str


class SuggestionsResponse(BaseModel):
    suggestions: list[str]
