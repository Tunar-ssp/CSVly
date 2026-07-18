"""SQLite persistence for DataEvents."""

from __future__ import annotations

import json
from datetime import datetime

from app.sessions.db import Database
from app.versioning.events import DataEvent


class EventStore:
    def __init__(self, db: Database):
        self._db = db

    def append(self, event: DataEvent) -> DataEvent:
        with self._db.tx() as cur:
            cur.execute(
                "INSERT INTO events (id, session_id, seq, version, parent_version, kind, tool,"
                " args, target_version, summary_key, summary_params, row_count_after,"
                " col_count_after, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.id,
                    event.session_id,
                    event.seq,
                    event.version,
                    event.parent_version,
                    event.kind.value,
                    event.tool,
                    json.dumps(event.args) if event.args is not None else None,
                    event.target_version,
                    event.summary_key,
                    json.dumps(event.summary_params),
                    event.row_count_after,
                    event.col_count_after,
                    event.created_at.isoformat(),
                ),
            )
        return event

    def list(self, session_id: str) -> list[DataEvent]:
        with self._db.tx() as cur:
            rows = cur.execute(
                "SELECT * FROM events WHERE session_id = ? ORDER BY seq", (session_id,)
            ).fetchall()
        return [
            DataEvent(
                id=r["id"],
                session_id=r["session_id"],
                seq=r["seq"],
                version=r["version"],
                parent_version=r["parent_version"],
                kind=r["kind"],
                tool=r["tool"],
                args=json.loads(r["args"]) if r["args"] else None,
                target_version=r["target_version"],
                summary_key=r["summary_key"],
                summary_params=json.loads(r["summary_params"]),
                row_count_after=r["row_count_after"],
                col_count_after=r["col_count_after"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def delete_for_session(self, session_id: str) -> None:
        with self._db.tx() as cur:
            cur.execute("DELETE FROM events WHERE session_id = ?", (session_id,))

    def next_seq_and_version(self, session_id: str) -> tuple[int, int]:
        with self._db.tx() as cur:
            row = cur.execute(
                "SELECT COALESCE(MAX(seq), -1) AS s, COALESCE(MAX(version), -1) AS v"
                " FROM events WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return row["s"] + 1, row["v"] + 1
