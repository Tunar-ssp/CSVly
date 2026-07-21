from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SendMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    # "fast" = flash-lite, instant; "deep" = flash + dynamic thinking for complex work
    mode: Literal["fast", "deep"] = "fast"


class SendMessageResponse(BaseModel):
    turn_id: str


class SuggestionsResponse(BaseModel):
    suggestions: list[str]
