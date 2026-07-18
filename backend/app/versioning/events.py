"""Event schema for the append-only, per-session dataset history.

v0 is always the uploaded file. Every mutation or revert appends one event and
produces a new version. Revert never deletes history — it creates a new
version whose data equals the target's ("undo as a new fact").
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.sessions.models import new_id, now_utc


class EventKind(StrEnum):
    UPLOAD = "upload"
    MUTATION = "mutation"
    REVERT = "revert"


class DataEvent(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    seq: int
    version: int  # version this event created
    parent_version: int
    kind: EventKind
    tool: str | None = None
    args: dict[str, Any] | None = None
    target_version: int | None = None  # for kind=revert
    summary_key: str
    summary_params: dict[str, Any] = Field(default_factory=dict)
    row_count_after: int
    col_count_after: int
    created_at: datetime = Field(default_factory=now_utc)


def effective_lineage(events: list[DataEvent], version: int) -> list[DataEvent]:
    """Resolve the chain of *mutation* events that produce `version` from v0.

    Revert events are pointers: the lineage of a revert's version equals the
    lineage of its target version.
    """
    by_version = {e.version: e for e in events}
    chain: list[DataEvent] = []
    current = version
    visited: set[int] = set()
    while current != 0:
        if current in visited:
            raise ValueError(f"cycle in event chain at version {current}")
        visited.add(current)
        event = by_version.get(current)
        if event is None:
            raise ValueError(f"missing event for version {current}")
        if event.kind == EventKind.REVERT:
            assert event.target_version is not None
            current = event.target_version
        elif event.kind == EventKind.MUTATION:
            chain.append(event)
            current = event.parent_version
        else:  # upload event is v0's own record; stop
            break
    chain.reverse()
    return chain
