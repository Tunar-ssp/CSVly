"""Per-session event bus bridging agent tasks to SSE endpoints.

One queue per session; events fan out to however many SSE connections are
listening (usually one). A small replay buffer lets a reconnecting client
catch up via Last-Event-ID.
"""

from __future__ import annotations

import asyncio
import itertools
from collections import defaultdict, deque
from dataclasses import dataclass, field

from app.agent.events import AgentEvent

REPLAY_BUFFER = 256


@dataclass
class _SessionChannel:
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    buffer: deque[tuple[int, AgentEvent]] = field(default_factory=lambda: deque(maxlen=REPLAY_BUFFER))
    counter: itertools.count = field(default_factory=lambda: itertools.count(1))


class EventBus:
    def __init__(self):
        self._channels: dict[str, _SessionChannel] = defaultdict(_SessionChannel)

    def publish(self, session_id: str, event: AgentEvent) -> None:
        channel = self._channels[session_id]
        event_id = next(channel.counter)
        channel.buffer.append((event_id, event))
        for q in list(channel.subscribers):
            q.put_nowait((event_id, event))

    def subscribe(self, session_id: str, last_event_id: int | None = None) -> asyncio.Queue:
        channel = self._channels[session_id]
        q: asyncio.Queue = asyncio.Queue()
        if last_event_id is not None:
            for eid, ev in channel.buffer:
                if eid > last_event_id:
                    q.put_nowait((eid, ev))
        channel.subscribers.add(q)
        return q

    def unsubscribe(self, session_id: str, q: asyncio.Queue) -> None:
        self._channels[session_id].subscribers.discard(q)

    def drop_session(self, session_id: str) -> None:
        self._channels.pop(session_id, None)
