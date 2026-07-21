"""PendingAction store: destructive mutations awaiting user confirmation.

Each action is pinned to the dataset version it was previewed against; if the
data changed meanwhile, confirming raises StaleActionError. Consuming an
action is atomic — a double click cannot apply it twice.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.errors import ActionNotFoundError, StaleActionError
from app.sessions.models import new_id

ACTION_TTL_S = 15 * 60


@dataclass
class PendingAction:
    session_id: str
    tool: str
    args: dict[str, Any]
    preview_payload: dict[str, Any]
    base_version: int  # version the preview was computed against
    id: str = field(default_factory=new_id)
    created_at: float = field(default_factory=time.monotonic)
    # paused agent-turn state (contents, declarations, ...) so the loop can
    # continue after the user confirms or declines; in-memory only
    resume: dict[str, Any] | None = None

    @property
    def expired(self) -> bool:
        return time.monotonic() - self.created_at > ACTION_TTL_S


class ConfirmationStore:
    def __init__(self):
        self._actions: dict[str, PendingAction] = {}

    def put(self, action: PendingAction) -> PendingAction:
        self._gc()
        self._actions[action.id] = action
        return action

    def consume(self, session_id: str, action_id: str, current_version: int) -> PendingAction:
        """Remove and return the action. Raises if missing, foreign, or stale."""
        action = self._actions.pop(action_id, None)
        if action is None or action.session_id != session_id or action.expired:
            raise ActionNotFoundError()
        if action.base_version != current_version:
            raise StaleActionError(
                params={"expected": action.base_version, "actual": current_version}
            )
        return action

    def cancel(self, session_id: str, action_id: str) -> PendingAction | None:
        """Remove and return the action (None if missing/foreign), so the
        caller can resume the paused agent turn with a 'declined' response."""
        action = self._actions.get(action_id)
        if action is None or action.session_id != session_id:
            return None
        del self._actions[action_id]
        return action

    def cancel_all(self, session_id: str) -> int:
        stale = [aid for aid, a in self._actions.items() if a.session_id == session_id]
        for aid in stale:
            del self._actions[aid]
        return len(stale)

    def _gc(self) -> None:
        expired = [aid for aid, a in self._actions.items() if a.expired]
        for aid in expired:
            del self._actions[aid]
