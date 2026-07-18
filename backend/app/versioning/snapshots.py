"""Parquet snapshot read/write and garbage collection."""

from __future__ import annotations

import logging

import polars as pl

from app.sessions.files import SessionFiles
from app.versioning.events import DataEvent, EventKind

log = logging.getLogger(__name__)


class SnapshotStore:
    def __init__(self, files: SessionFiles):
        self._files = files

    def write(self, version: int, df: pl.DataFrame) -> None:
        path = self._files.snapshot_path(version)
        tmp = path.with_suffix(".parquet.tmp")
        df.write_parquet(tmp)
        tmp.replace(path)  # atomic on same filesystem

    def read(self, version: int) -> pl.DataFrame | None:
        path = self._files.snapshot_path(version)
        if not path.exists():
            return None
        try:
            return pl.read_parquet(path)
        except Exception as e:
            log.warning("corrupt snapshot v%d: %s", version, e)
            return None

    def exists(self, version: int) -> bool:
        return self._files.snapshot_path(version).exists()

    def gc(self, events: list[DataEvent], current_version: int, keep_last: int, max_total: int) -> None:
        """Delete middle snapshots when there are too many.

        Always kept: v0, the current version, the last `keep_last` versions,
        and every revert target (cheap to relink from).
        """
        existing = self._files.existing_snapshots()
        if len(existing) <= max_total:
            return
        keep: set[int] = {0, current_version}
        keep.update(sorted(existing)[-keep_last:])
        keep.update(
            e.target_version for e in events if e.kind == EventKind.REVERT and e.target_version is not None
        )
        for v in existing:
            if v not in keep:
                log.info("gc snapshot v%d", v)
                self._files.delete_snapshot(v)
