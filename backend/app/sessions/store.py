"""SQLite repositories for sessions and chat messages."""

from __future__ import annotations

import json
from datetime import datetime

from app.errors import SessionNotFoundError
from app.sessions.db import Database
from app.sessions.models import ChatMessage, Session


class SessionStore:
    def __init__(self, db: Database):
        self._db = db

    def create(self, session: Session) -> Session:
        with self._db.tx() as cur:
            cur.execute(
                "INSERT INTO sessions (id, language, created_at, filename, current_version, has_data)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session.id,
                    session.language.value,
                    session.created_at.isoformat(),
                    session.filename,
                    session.current_version,
                    int(session.has_data),
                ),
            )
        return session

    def get(self, session_id: str) -> Session:
        with self._db.tx() as cur:
            row = cur.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise SessionNotFoundError()
        return Session(
            id=row["id"],
            language=row["language"],
            created_at=datetime.fromisoformat(row["created_at"]),
            filename=row["filename"],
            current_version=row["current_version"],
            has_data=bool(row["has_data"]),
        )

    def list(self) -> list[Session]:
        with self._db.tx() as cur:
            rows = cur.execute("SELECT id FROM sessions ORDER BY created_at DESC").fetchall()
        return [self.get(r["id"]) for r in rows]

    def update(self, session: Session) -> None:
        with self._db.tx() as cur:
            cur.execute(
                "UPDATE sessions SET language=?, filename=?, current_version=?, has_data=?"
                " WHERE id=?",
                (
                    session.language.value,
                    session.filename,
                    session.current_version,
                    int(session.has_data),
                    session.id,
                ),
            )
            if cur.rowcount == 0:
                raise SessionNotFoundError()

    def delete(self, session_id: str) -> None:
        with self._db.tx() as cur:
            cur.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            if cur.rowcount == 0:
                raise SessionNotFoundError()


class MessageStore:
    def __init__(self, db: Database):
        self._db = db

    def add(self, msg: ChatMessage) -> ChatMessage:
        with self._db.tx() as cur:
            cur.execute(
                "INSERT INTO messages (id, session_id, role, content, created_at, code, chart, meta)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    msg.id,
                    msg.session_id,
                    msg.role.value,
                    msg.content,
                    msg.created_at.isoformat(),
                    msg.code,
                    json.dumps(msg.chart) if msg.chart is not None else None,
                    json.dumps(msg.meta),
                ),
            )
        return msg

    def first_user_texts(self) -> dict[str, str]:
        """First non-empty user message per session, for history titles."""
        q = (
            "SELECT session_id, content FROM messages"
            " WHERE role = 'user' AND content != ''"
            " ORDER BY created_at, rowid"
        )
        with self._db.tx() as cur:
            rows = cur.execute(q).fetchall()
        titles: dict[str, str] = {}
        for r in rows:
            titles.setdefault(r["session_id"], r["content"])
        return titles

    def list(self, session_id: str, limit: int | None = None) -> list[ChatMessage]:
        q = "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at, rowid"
        with self._db.tx() as cur:
            rows = cur.execute(q, (session_id,)).fetchall()
        msgs = [
            ChatMessage(
                id=r["id"],
                session_id=r["session_id"],
                role=r["role"],
                content=r["content"],
                created_at=datetime.fromisoformat(r["created_at"]),
                code=r["code"],
                chart=json.loads(r["chart"]) if r["chart"] else None,
                meta=json.loads(r["meta"]),
            )
            for r in rows
        ]
        return msgs[-limit:] if limit else msgs
