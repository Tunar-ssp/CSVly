"""Cancelling an in-progress turn (the stop-generation feature)."""

from __future__ import annotations

import asyncio

import pytest

from app.agent.confirmation import ConfirmationStore
from app.agent.orchestrator import AgentOrchestrator
from app.agent.tools.registry import ToolRegistry
from app.ingestion.models import FileMeta
from app.ingestion.profiler import build_profile
from app.streaming.bus import EventBus


class HangingGemini:
    """Never resolves until cancelled — simulates a slow in-flight turn."""

    async def generate_with_tools_stream(self, system, contents, declarations):
        yield "partial answer that never finishes"
        await asyncio.Event().wait()  # hang forever
        yield None  # pragma: no cover — unreachable, keeps this an async generator


class NoopProfiles:
    def save_meta(self, session_id, meta) -> None:
        pass


@pytest.fixture
def orch(stores, vm, seeded):
    _, messages_db, _ = stores
    vm_, session, df = seeded
    registry = ToolRegistry(include_run_code=False)
    bus = EventBus()
    orchestrator = AgentOrchestrator(
        HangingGemini(),  # type: ignore[arg-type]
        registry,
        vm_,
        messages_db,
        ConfirmationStore(),
        bus,
        None,
        NoopProfiles(),
    )
    meta = FileMeta(filename="satislar.csv", size_bytes=1, format="csv")
    profile = build_profile(df, meta)
    return orchestrator, session, profile, bus


async def test_stop_turn_cancels_running_task_and_emits_done(orch):
    orchestrator, session, profile, bus = orch
    queue = bus.subscribe(session.id)

    task = asyncio.create_task(orchestrator.run_turn(session, profile, "hello"))
    await asyncio.sleep(0.05)  # let it start and register itself

    assert orchestrator.stop_turn(session.id) is True
    await asyncio.wait_for(task, timeout=1.0)

    events = []
    while not queue.empty():
        _, event = queue.get_nowait()
        events.append(event)
    bus.unsubscribe(session.id, queue)

    types = [e.type for e in events]
    assert "done" in types
    assert "error" not in types


async def test_stop_turn_no_running_turn_returns_false(orch):
    orchestrator, session, _profile, _bus = orch
    assert orchestrator.stop_turn(session.id) is False
