"""Scripted conversation against a FakeGemini — no keys, no network.

Covers: question → analysis tool → answer with chart; destructive mutation →
confirmation event → confirm → version_created; tool error → repair.
"""

from __future__ import annotations

import pytest

from app.agent.confirmation import ConfirmationStore
from app.agent.orchestrator import AgentOrchestrator
from app.agent.tools.registry import ToolRegistry
from app.ingestion.models import FileMeta
from app.ingestion.profiler import build_profile
from app.llm.client import LLMTurn, ToolCall
from app.streaming.bus import EventBus


class FakeGemini:
    """Replays a scripted list of LLMTurns."""

    def __init__(self, turns: list[LLMTurn]):
        self.turns = list(turns)
        self.calls: list[dict] = []

    async def generate_with_tools(self, system, contents, declarations):
        self.calls.append({"system": system, "contents": contents})
        if not self.turns:
            return LLMTurn(text="(script exhausted)")
        return self.turns.pop(0)

    async def generate_with_tools_stream(self, system, contents, declarations):
        turn = await self.generate_with_tools(system, contents, declarations)
        if turn.text:
            yield turn.text
        yield turn


class NoopProfiles:
    """Stub ProfileSaver — unused unless a test exercises dataset generation."""

    def save_meta(self, session_id, meta) -> None:
        pass

    def get(self, session):
        raise RuntimeError("no profile in this harness")  # resume falls back to stale prompt


@pytest.fixture
def harness(stores, vm, seeded):
    _, messages_db, _ = stores
    vm_, session, df = seeded
    registry = ToolRegistry(include_run_code=False)
    bus = EventBus()
    confirmations = ConfirmationStore()
    messages = messages_db

    def make(turns):
        orch = AgentOrchestrator(
            FakeGemini(turns),  # type: ignore[arg-type]
            registry,
            vm_,
            messages,
            confirmations,
            bus,
            None,
            NoopProfiles(),
        )
        return orch

    meta = FileMeta(filename="satislar.csv", size_bytes=1, format="csv")
    profile = build_profile(df, meta)
    return make, session, profile, bus


async def collect_events(bus, session_id, run_coro):
    queue = bus.subscribe(session_id)
    await run_coro
    events = []
    while not queue.empty():
        _, event = queue.get_nowait()
        events.append(event)
    bus.unsubscribe(session_id, queue)
    return events


async def test_question_with_analysis_tool_and_chart(harness):
    make, session, profile, bus = harness
    orch = make(
        [
            LLMTurn(tool_calls=[ToolCall("value_counts", {"column": "kateqoriya"})]),
            LLMTurn(text="Ən çox Elektronika satılır."),
        ]
    )
    events = await collect_events(
        bus, session.id, orch.run_turn(session, profile, "hansı kateqoriya çoxdur?")
    )
    types = [e.type for e in events]
    assert "tool_status" in types
    assert "chart" in types
    assert "token" in types
    assert types[-1] == "done"


async def test_destructive_mutation_pauses_then_confirms(harness):
    make, session, profile, bus = harness
    orch = make([LLMTurn(tool_calls=[ToolCall("drop_null_rows", {"column": "qiymet"})])])
    events = await collect_events(
        bus, session.id, orch.run_turn(session, profile, "boş qiymətləri sil")
    )
    confirmation = next(e for e in events if e.type == "confirmation_required")
    assert confirmation.payload["rows_before"] == 5
    assert confirmation.payload["rows_after"] == 3
    assert confirmation.payload["new_version"] == 1

    payload = await orch.confirm_action(session, confirmation.payload["action_id"])
    assert payload["version"] == 1
    assert payload["row_count"] == 3
    assert session.current_version == 1


async def test_confirm_resumes_the_paused_plan(harness):
    """After the user confirms a destructive step, the agent loop continues:
    the model receives the function response and finishes its multi-step plan."""
    import asyncio

    make, session, profile, bus = harness
    orch = make(
        [
            LLMTurn(tool_calls=[ToolCall("drop_null_rows", {"column": "qiymet"})]),
            LLMTurn(text="Silindi. İndi növbəti addım tamamlandı."),
        ]
    )
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "təmizlə"))
    confirmation = next(e for e in events if e.type == "confirmation_required")

    queue = bus.subscribe(session.id)
    await orch.confirm_action(session, confirmation.payload["action_id"])
    # the continuation runs as a background task — give it a beat
    for _ in range(50):
        await asyncio.sleep(0.01)
        task = orch._running.get(session.id)
        if task is None or task.done():
            break
    resumed = []
    while not queue.empty():
        _, event = queue.get_nowait()
        resumed.append(event)
    bus.unsubscribe(session.id, queue)

    types = [e.type for e in resumed]
    assert "turn_started" in types  # a fresh turn continued the plan
    assert "message_saved" in types  # and produced a final assistant answer
    # the model got the applied-confirmation as a function response
    fake = orch._llm
    last_contents = fake.calls[-1]["contents"]
    assert any(
        getattr(p, "function_response", None) is not None
        for c in last_contents
        for p in (c.parts or [])
    )


async def test_cancel_discards_action(harness):
    make, session, profile, bus = harness
    orch = make([LLMTurn(tool_calls=[ToolCall("drop_null_rows", {})])])
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "sil"))
    confirmation = next(e for e in events if e.type == "confirmation_required")
    assert orch.cancel_action(session, confirmation.payload["action_id"])
    assert session.current_version == 0


async def test_bad_tool_args_are_fed_back_for_repair(harness):
    make, session, profile, bus = harness
    fake_turns = [
        LLMTurn(tool_calls=[ToolCall("value_counts", {"column": "NO_SUCH"})]),
        LLMTurn(tool_calls=[ToolCall("value_counts", {"column": "mehsul"})]),
        LLMTurn(text="Düzəltdim."),
    ]
    orch = make(fake_turns)
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "say"))
    assert events[-1].type == "done"
    assert any(e.type == "token" for e in events)


async def test_non_destructive_mutation_applies_immediately(harness):
    make, session, profile, bus = harness
    orch = make(
        [
            LLMTurn(
                tool_calls=[ToolCall("rename_column", {"column": "mehsul", "new_name": "product"})]
            ),
            LLMTurn(text="Ad dəyişdirildi."),
        ]
    )
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "rename"))
    assert any(e.type == "version_created" for e in events)
    assert session.current_version == 1


async def test_iteration_cap_ends_gracefully(harness):
    make, session, profile, bus = harness
    endless = [LLMTurn(tool_calls=[ToolCall("show_rows", {})]) for _ in range(10)]
    orch = make(endless)
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "loop"))
    assert events[-1].type == "done"
    assert any(e.type == "error" and e.payload.get("key") == "error.agent_loop_limit" for e in events)


async def test_new_message_cancels_pending_confirmation(harness):
    make, session, profile, bus = harness
    orch = make(
        [
            LLMTurn(tool_calls=[ToolCall("drop_null_rows", {})]),
            LLMTurn(text="Cavab."),
        ]
    )
    events = await collect_events(bus, session.id, orch.run_turn(session, profile, "sil"))
    confirmation = next(e for e in events if e.type == "confirmation_required")
    # user asks something new instead of confirming
    await collect_events(bus, session.id, orch.run_turn(session, profile, "başqa sual"))
    from app.errors import ActionNotFoundError

    with pytest.raises(ActionNotFoundError):
        await orch.confirm_action(session, confirmation.payload["action_id"])


async def test_generate_sample_dataset_creates_real_v0(stores, vm, session):
    """No-data turn: the LLM calls generate_sample_dataset instead of the
    normal tool set, and it must produce a real, loadable v0 dataset."""
    _, messages_db, _ = stores
    registry = ToolRegistry(include_run_code=False)
    bus = EventBus()
    orch = AgentOrchestrator(
        FakeGemini(
            [
                LLMTurn(
                    tool_calls=[
                        ToolCall(
                            "generate_sample_dataset",
                            {
                                "columns": [
                                    {"name": "id", "kind": "id"},
                                    {"name": "name", "kind": "name"},
                                    {
                                        "name": "segment",
                                        "kind": "category",
                                        "categories": ["A", "B"],
                                    },
                                ],
                                "row_count": 25,
                                "filename": "sample.csv",
                            },
                        )
                    ]
                ),
                LLMTurn(text="Hazırladım."),
            ]
        ),  # type: ignore[arg-type]
        registry,
        vm,
        messages_db,
        ConfirmationStore(),
        bus,
        None,
        NoopProfiles(),
    )
    assert session.has_data is False
    events = await collect_events(bus, session.id, orch.run_turn(session, None, "mənə data hazırla"))
    assert any(e.type == "version_created" for e in events)
    assert session.has_data is True
    assert session.current_version == 0
    df = vm.load_version(session)
    assert df.height == 25
    assert df.columns == ["id", "name", "segment"]
