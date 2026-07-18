"""SSE endpoint helper: heartbeats, Last-Event-ID resume, clean disconnects."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from app.streaming.bus import EventBus

HEARTBEAT_S = 15.0


async def sse_stream(
    bus: EventBus, session_id: str, last_event_id: int | None
) -> AsyncIterator[dict]:
    """Yields dicts for sse-starlette's EventSourceResponse."""
    queue = bus.subscribe(session_id, last_event_id)
    try:
        while True:
            try:
                event_id, event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                yield {"comment": "keepalive"}
                continue
            yield {
                "id": str(event_id),
                "event": event.type,
                "data": json.dumps(
                    {"turn_id": event.turn_id, **event.payload}, ensure_ascii=False, default=str
                ),
            }
    finally:
        bus.unsubscribe(session_id, queue)
