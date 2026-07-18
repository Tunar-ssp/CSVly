from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from app.agent.tools.registry import ToolRegistry
from app.sessions.db import Database
from app.sessions.models import Session
from app.sessions.store import MessageStore, SessionStore
from app.versioning.event_store import EventStore
from app.versioning.version_manager import VersionManager

FIXTURES = Path(__file__).parent / "fixtures" / "csv"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "test.sqlite3")


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


@pytest.fixture
def stores(db):
    return SessionStore(db), MessageStore(db), EventStore(db)


@pytest.fixture
def vm(stores, registry, tmp_path) -> VersionManager:
    sessions, _, events = stores
    return VersionManager(sessions, events, registry, tmp_path)


@pytest.fixture
def session(stores) -> Session:
    sessions, _, _ = stores
    return sessions.create(Session(language="az"))


@pytest.fixture
def sales_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "tarix": ["2025-01-05", "2025-01-06", "2025-01-06", "2025-02-10", "2025-02-11"],
            "mehsul": ["Telefon", "Kofta", "Kofta", "Noutbuk", "Telefon"],
            "qiymet": [1200.5, None, None, 2500.0, 900.0],
            "kateqoriya": ["Elektronika", "Geyim", "Geyim", "Elektronika", "Elektronika"],
        }
    )


@pytest.fixture
async def seeded(vm, session, sales_df):
    await vm.record_upload(session, sales_df, {"filename": "satislar.csv"})
    return vm, session, sales_df
