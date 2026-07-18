"""SQLite connection management and schema migrations.

A single connection with a lock is enough for this single-node app; SQLite
serializes writes anyway. WAL mode keeps readers unblocked.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)

MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE sessions (
        id TEXT PRIMARY KEY,
        language TEXT NOT NULL,
        created_at TEXT NOT NULL,
        filename TEXT,
        current_version INTEGER NOT NULL DEFAULT 0,
        has_data INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        code TEXT,
        chart TEXT,
        meta TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_messages_session ON messages(session_id, created_at);
    CREATE TABLE events (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL,
        version INTEGER NOT NULL,
        parent_version INTEGER NOT NULL,
        kind TEXT NOT NULL,
        tool TEXT,
        args TEXT,
        target_version INTEGER,
        summary_key TEXT NOT NULL,
        summary_params TEXT NOT NULL DEFAULT '{}',
        row_count_after INTEGER NOT NULL,
        col_count_after INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(session_id, seq),
        UNIQUE(session_id, version)
    );
    """,
]


class Database:
    def __init__(self, path: Path):
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self) -> None:
        with self.tx() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = cur.execute("SELECT version FROM schema_version").fetchone()
            current = row["version"] if row else 0
            for i, ddl in enumerate(MIGRATIONS[current:], start=current + 1):
                log.info("applying db migration v%d", i)
                cur.executescript(ddl)
                if row:
                    cur.execute("UPDATE schema_version SET version = ?", (i,))
                else:
                    cur.execute("INSERT INTO schema_version (version) VALUES (?)", (i,))
                    row = {"version": i}

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def close(self) -> None:
        self._conn.close()
