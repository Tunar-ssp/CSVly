"""Typed events streamed from the agent to the frontend over SSE."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentEvent(BaseModel):
    type: Literal[
        "turn_started",
        "token",  # incremental answer text
        "tool_status",  # "running value_counts..." indicator
        "code",  # code that was executed (for the Show Code panel)
        "chart",  # validated ChartSpec payload
        "confirmation_required",  # destructive mutation awaiting user decision
        "version_created",  # a mutation/revert produced a new version
        "message_saved",  # final assistant message persisted (id included)
        "error",  # translated error {key, params}
        "done",
    ]
    turn_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
