"""VersionManager: the single write path for dataset versions.

Invariants:
- v0 parquet always exists (written at upload).
- Snapshot parquet is written *before* its event is appended; a crash between
  the two leaves only an orphan file, removed by GC.
- All mutations for one session run under one asyncio.Lock.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any, Protocol

import polars as pl

from app.errors import ConcurrentMutationError, NothingToUndoError, VersionNotFoundError
from app.sessions.files import SessionFiles
from app.sessions.models import Session
from app.sessions.store import SessionStore
from app.versioning.event_store import EventStore
from app.versioning.events import DataEvent, EventKind, effective_lineage
from app.versioning.snapshots import SnapshotStore

log = logging.getLogger(__name__)


class MutationApplier(Protocol):
    """Implemented by the agent tool registry; lets replay re-run mutations
    without versioning importing agent code."""

    def apply_mutation(self, tool: str, args: dict[str, Any], df: pl.DataFrame) -> pl.DataFrame: ...


class VersionManager:
    def __init__(
        self,
        session_store: SessionStore,
        event_store: EventStore,
        applier: MutationApplier,
        data_dir,
        snapshot_keep_last: int = 5,
        snapshot_max_total: int = 20,
    ):
        self._sessions = session_store
        self._events = event_store
        self._applier = applier
        self._data_dir = data_dir
        self._keep_last = snapshot_keep_last
        self._max_total = snapshot_max_total
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def _snapshots(self, session_id: str) -> SnapshotStore:
        return SnapshotStore(SessionFiles(self._data_dir, session_id))

    # ---------- reads ----------

    def load_version(self, session: Session, version: int | None = None) -> pl.DataFrame:
        """Load a version's DataFrame, rebuilding via replay if GC'd."""
        v = session.current_version if version is None else version
        snaps = self._snapshots(session.id)
        df = snaps.read(v)
        if df is not None:
            return df
        events = self._events.list(session.id)
        if v != 0 and not any(e.version == v for e in events):
            raise VersionNotFoundError(params={"version": v})
        df = self._rebuild(session.id, v, events)
        snaps.write(v, df)  # re-materialize for next time
        return df

    def _rebuild(self, session_id: str, version: int, events: list[DataEvent]) -> pl.DataFrame:
        snaps = self._snapshots(session_id)
        base = snaps.read(0)
        if base is None:
            raise VersionNotFoundError(params={"version": 0})
        if version == 0:
            return base
        df = base
        for event in effective_lineage(events, version):
            df = self._applier.apply_mutation(event.tool or "", event.args or {}, df)
        return df

    def list_events(self, session_id: str) -> list[DataEvent]:
        return self._events.list(session_id)

    # ---------- writes ----------

    async def record_upload(self, session: Session, df: pl.DataFrame, summary_params: dict) -> DataEvent:
        async with self._acquire(session.id):
            snaps = self._snapshots(session.id)
            snaps.write(0, df)
            seq, _ = self._events.next_seq_and_version(session.id)
            event = DataEvent(
                session_id=session.id,
                seq=seq,
                version=0,
                parent_version=0,
                kind=EventKind.UPLOAD,
                summary_key="event.uploaded",
                summary_params=summary_params,
                row_count_after=df.height,
                col_count_after=df.width,
            )
            self._events.append(event)
            session.current_version = 0
            session.has_data = True
            self._sessions.update(session)
            return event

    async def apply_mutation(
        self,
        session: Session,
        tool: str,
        args: dict[str, Any],
        summary_key: str,
        summary_params: dict[str, Any],
        expected_parent: int | None = None,
    ) -> tuple[DataEvent, pl.DataFrame]:
        """Execute a mutation tool on the current version, producing v(N+1)."""
        async with self._acquire(session.id):
            if expected_parent is not None and expected_parent != session.current_version:
                raise ConcurrentMutationError()
            df = self.load_version(session)
            new_df = self._applier.apply_mutation(tool, args, df)
            event = self._commit(
                session,
                new_df,
                kind=EventKind.MUTATION,
                tool=tool,
                args=args,
                summary_key=summary_key,
                summary_params=summary_params,
            )
            return event, new_df

    async def revert(self, session: Session, target_version: int) -> tuple[DataEvent, pl.DataFrame]:
        """Create a new version whose data equals `target_version`'s.

        Idempotent: reverting to the version already active, or repeating the
        exact same revert the session is already sitting on, is a no-op —
        it returns the existing event instead of minting a new one. This is
        what stops the version list from ballooning when a revert link in
        the chat/sidebar gets clicked more than once."""
        async with self._acquire(session.id):
            events = self._events.list(session.id)
            if target_version != 0 and not any(e.version == target_version for e in events):
                raise VersionNotFoundError(params={"version": target_version})
            if target_version == session.current_version:
                current_event = next(e for e in events if e.version == session.current_version)
                return current_event, self.load_version(session, target_version)
            last = events[-1] if events else None
            if (
                last is not None
                and last.version == session.current_version
                and last.kind == EventKind.REVERT
                and last.target_version == target_version
            ):
                return last, self.load_version(session, target_version)
            df = self.load_version(session, target_version)
            event = self._commit(
                session,
                df,
                kind=EventKind.REVERT,
                target_version=target_version,
                summary_key="event.reverted",
                summary_params={"target": target_version},
            )
            return event, df

    async def undo(self, session: Session) -> tuple[DataEvent, pl.DataFrame]:
        """Step back through the data lineage.

        Resolves the current version through any revert chain first, so
        repeated undo keeps walking BACKWARD through the mutation history
        (v4 -> v3 -> v2 -> ...) instead of bouncing between the last two
        states (undoing a revert would otherwise redo the mutation)."""
        events = self._events.list(session.id)
        by_version = {e.version: e for e in events}
        current = session.current_version
        current_event = by_version.get(current)
        if current_event is None:
            raise VersionNotFoundError(params={"version": current})
        if current == 0:
            raise NothingToUndoError()
        base = current_event
        seen: set[int] = set()
        while base.kind == EventKind.REVERT and base.version not in seen:
            seen.add(base.version)
            target = by_version.get(base.target_version)
            if target is None or target.version == 0:
                raise NothingToUndoError()  # already at the original data
            base = target
        if base.version == 0:
            raise NothingToUndoError()
        return await self.revert(session, base.parent_version)

    def _commit(
        self,
        session: Session,
        df: pl.DataFrame,
        *,
        kind: EventKind,
        tool: str | None = None,
        args: dict[str, Any] | None = None,
        target_version: int | None = None,
        summary_key: str,
        summary_params: dict[str, Any],
    ) -> DataEvent:
        seq, version = self._events.next_seq_and_version(session.id)
        snaps = self._snapshots(session.id)
        snaps.write(version, df)  # parquet first, event second
        event = DataEvent(
            session_id=session.id,
            seq=seq,
            version=version,
            parent_version=session.current_version,
            kind=kind,
            tool=tool,
            args=args,
            target_version=target_version,
            summary_key=summary_key,
            summary_params=summary_params,
            row_count_after=df.height,
            col_count_after=df.width,
        )
        # parquet was written first; if append fails the orphan file is GC'd later
        self._events.append(event)
        session.current_version = version
        self._sessions.update(session)
        snaps.gc(self._events.list(session.id), version, self._keep_last, self._max_total)
        log.info("session %s: %s -> v%d (%d rows)", session.id[:8], kind.value, version, df.height)
        return event

    def _acquire(self, session_id: str) -> asyncio.Lock:
        return self._locks[session_id]
