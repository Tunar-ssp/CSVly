"""Replay integrity: rebuild a version from v0 + events and compare to snapshot."""

from __future__ import annotations

import logging

import polars as pl

from app.sessions.models import Session
from app.versioning.version_manager import VersionManager

log = logging.getLogger(__name__)


def verify_integrity(vm: VersionManager, session: Session) -> bool:
    """Rebuild the current version purely from events and compare with the
    stored snapshot. Used by tests and the health endpoint."""
    events = vm.list_events(session.id)
    snapshot = vm.load_version(session)
    rebuilt = vm._rebuild(session.id, session.current_version, events)
    try:
        return snapshot.equals(rebuilt)
    except Exception as e:
        log.warning("integrity comparison failed: %s", e)
        return False
