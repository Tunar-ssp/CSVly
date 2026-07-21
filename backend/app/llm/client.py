"""GeminiClient: all Gemini calls funnel through the KeyPool.

Three modes:
- stream_text: plain streamed generation
- generate_with_tools: one non-streamed turn with function-calling
- generate_json: structured JSON output (suggestions etc.)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as gt

from app.errors import LLMBlockedError, LLMError, LLMParseError
from app.llm.key_pool import AuthError, KeyPool, RateLimitedError, ServerError
from app.llm.parsing import extract_json

log = logging.getLogger(__name__)


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass
class LLMTurn:
    """Result of one model turn: text and/or tool calls."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_parts: list[Any] = field(default_factory=list)


def _translate_error(e: Exception) -> Exception:
    if isinstance(e, genai_errors.APIError):
        code = getattr(e, "code", None) or 0
        message = str(e)
        if code == 429:
            retry_after = _parse_retry_delay(message)
            daily = "PerDay" in message or "per day" in message.lower()
            return RateLimitedError(retry_after, daily=daily)
        if code in (401, 403) or "API_KEY_INVALID" in message or "API key not valid" in message:
            return AuthError(message)
        if code >= 500 or code == 0:
            return ServerError(message)
        # remaining 4xx (bad request, malformed content, ...) — surface as a typed
        # LLM error so the user sees a translated message, never error.internal
        log.warning("gemini %s error: %s", code, message[:500])
        return LLMError(params={"status": code})
    if isinstance(e, (asyncio.TimeoutError, TimeoutError, ConnectionError)):
        return ServerError(str(e))
    return e


def _parse_retry_delay(message: str) -> float | None:
    m = re.search(r"retry.{0,20}?(\d+(?:\.\d+)?)\s*s", message, re.IGNORECASE)
    return float(m.group(1)) if m else None


class GeminiClient:
    def __init__(
        self,
        pool: KeyPool,
        model: str,
        max_output_tokens: int = 4096,
        timeout_s: float = 60.0,
        thinking_budget: int | None = 0,
        hedge_delay_s: float | None = 5.0,
    ):
        self._pool = pool
        self._model = model
        self._max_tokens = max_output_tokens
        self._timeout = timeout_s
        self._thinking_budget = thinking_budget
        # free-tier latency is erratic (the same call can take 0.5s or 40s); if
        # the first attempt hasn't yielded anything after this delay, race a
        # second key and keep whichever streams first. None disables hedging.
        self._hedge_delay = hedge_delay_s

    def _client(self, api_key: str) -> genai.Client:
        return genai.Client(api_key=api_key)

    def _config(self, **overrides: Any) -> gt.GenerateContentConfig:
        if self._thinking_budget is not None:
            overrides.setdefault(
                "thinking_config", gt.ThinkingConfig(thinking_budget=self._thinking_budget)
            )
        return gt.GenerateContentConfig(
            max_output_tokens=self._max_tokens,
            temperature=0.2,
            **overrides,
        )

    # ---------- plain streaming ----------

    async def stream_text(
        self, system: str, contents: list[gt.Content]
    ) -> AsyncIterator[str]:
        """Streamed text generation. Key selection happens once per call; a 429
        mid-stream falls back to a non-streamed retry on another key."""
        queue: asyncio.Queue[str | None | Exception] = asyncio.Queue()

        async def run(api_key: str) -> None:
            client = self._client(api_key)
            try:
                stream = await client.aio.models.generate_content_stream(
                    model=self._model,
                    contents=contents,
                    config=self._config(system_instruction=system),
                )
                async for chunk in stream:
                    if chunk.text:
                        await queue.put(chunk.text)
                await queue.put(None)
            except Exception as e:
                raise _translate_error(e) from e

        task = asyncio.create_task(self._pool.execute(run))
        try:
            while True:
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    {getter, task}, return_when=asyncio.FIRST_COMPLETED, timeout=self._timeout
                )
                if getter in done:
                    item = getter.result()
                    if item is None:
                        break
                    yield item  # type: ignore[misc]
                    continue
                getter.cancel()
                if task in done:
                    task.result()  # raises translated pool error
                    break
                raise ServerError("stream timed out")
        finally:
            if not task.done():
                task.cancel()

    # ---------- streamed function calling ----------

    async def generate_with_tools_stream(
        self,
        system: str,
        contents: list[gt.Content],
        tool_declarations: list[dict[str, Any]],
    ) -> AsyncIterator[str | LLMTurn]:
        """Like generate_with_tools, but yields text deltas as they arrive and
        finally yields the completed LLMTurn (accumulated text + tool_calls)
        once the stream ends. Callers should treat the last yielded item
        (an LLMTurn instance) as the result; everything before it is text.

        Hedging: if the first attempt produces nothing within hedge_delay_s, a
        second attempt starts on another key; the first attempt to yield wins
        and the loser is cancelled."""
        tools = None
        if tool_declarations:
            declarations = [gt.FunctionDeclaration(**d) for d in tool_declarations]
            tools = [gt.Tool(function_declarations=declarations)]

        def start_attempt() -> tuple[asyncio.Queue[str | LLMTurn | None], asyncio.Task]:
            queue: asyncio.Queue[str | LLMTurn | None] = asyncio.Queue()

            async def run(api_key: str) -> None:
                client = self._client(api_key)
                try:
                    stream = await client.aio.models.generate_content_stream(
                        model=self._model,
                        contents=contents,
                        config=self._config(system_instruction=system, tools=tools),
                    )
                    text = ""
                    tool_calls: list[ToolCall] = []
                    raw_parts: list[Any] = []
                    finish = ""
                    async for chunk in stream:
                        candidates = getattr(chunk, "candidates", None) or []
                        if not candidates:
                            continue
                        candidate = candidates[0]
                        finish = str(getattr(candidate, "finish_reason", "") or finish)
                        content = candidate.content
                        for part in (content.parts or []) if content else []:
                            if getattr(part, "function_call", None):
                                fc = part.function_call
                                tool_calls.append(
                                    ToolCall(name=fc.name or "", args=dict(fc.args or {}))
                                )
                                raw_parts.append(part)
                            elif getattr(part, "text", None):
                                text += part.text
                                raw_parts.append(part)
                                await queue.put(part.text)
                    if "MALFORMED_FUNCTION_CALL" in finish:
                        raise ServerError(f"malformed function call (finish_reason={finish})")
                    if not raw_parts and "STOP" not in finish:
                        raise ServerError(f"empty model turn (finish_reason={finish or 'unknown'})")
                    await queue.put(LLMTurn(text=text, tool_calls=tool_calls, raw_parts=raw_parts))
                    await queue.put(None)
                except Exception as e:
                    raise _translate_error(e) from e

            return queue, asyncio.create_task(self._pool.execute(run))

        attempts: list[tuple[asyncio.Queue[str | LLMTurn | None], asyncio.Task]] = [start_attempt()]
        try:
            # ---- phase 1: wait for the first item from any attempt ----
            getters = {id(q): asyncio.create_task(q.get()) for q, _ in attempts}
            winner_q: asyncio.Queue[str | LLMTurn | None] | None = None
            first_item: str | LLMTurn | None = None
            hedged = False
            while winner_q is None:
                delay = (
                    self._hedge_delay
                    if (self._hedge_delay is not None and not hedged)
                    else self._timeout
                )
                pending_tasks = {t for _, t in attempts if not t.done()}
                done, _ = await asyncio.wait(
                    set(getters.values()) | pending_tasks,
                    return_when=asyncio.FIRST_COMPLETED,
                    timeout=delay,
                )
                claimed = next(
                    ((q, getters[id(q)]) for q, _ in attempts if getters[id(q)] in done), None
                )
                if claimed:
                    winner_q, getter = claimed
                    first_item = getter.result()
                    break
                if done:  # an attempt task ended; queued items are claimed next loop
                    if any(q.qsize() > 0 for q, _ in attempts):
                        continue
                    if all(t.done() for _, t in attempts):
                        for _, t in attempts:
                            t.result()  # raises the first translated pool error
                        raise ServerError("model returned nothing")
                    continue  # one attempt died, the other is still going
                if self._hedge_delay is not None and not hedged:
                    hedged = True
                    log.info("hedging: first attempt silent after %.1fs, racing a second key",
                             self._hedge_delay)
                    q, t = start_attempt()
                    attempts.append((q, t))
                    getters[id(q)] = asyncio.create_task(q.get())
                    continue
                raise ServerError("stream timed out")

            # cancel the losing attempt(s)
            for q, t in attempts:
                if q is not winner_q and not t.done():
                    t.cancel()
            for q, _ in attempts:
                if q is not winner_q:
                    getters[id(q)].cancel()
            task = next(t for q, t in attempts if q is winner_q)

            # ---- phase 2: drain the winning stream ----
            item = first_item
            while True:
                if item is None:
                    break
                yield item
                getter = asyncio.create_task(winner_q.get())
                done, _ = await asyncio.wait(
                    {getter, task}, return_when=asyncio.FIRST_COMPLETED, timeout=self._timeout
                )
                if getter in done:
                    item = getter.result()
                    continue
                getter.cancel()
                if task in done:
                    task.result()  # raises translated pool error
                    break
                raise ServerError("stream timed out")
        finally:
            for _, t in attempts:
                if not t.done():
                    t.cancel()

    # ---------- function calling ----------

    async def generate_with_tools(
        self,
        system: str,
        contents: list[gt.Content],
        tool_declarations: list[dict[str, Any]],
    ) -> LLMTurn:
        tools = None
        if tool_declarations:
            declarations = [gt.FunctionDeclaration(**d) for d in tool_declarations]
            tools = [gt.Tool(function_declarations=declarations)]

        async def run(api_key: str) -> LLMTurn:
            client = self._client(api_key)
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=self._model,
                        contents=contents,
                        config=self._config(system_instruction=system, tools=tools),
                    ),
                    timeout=self._timeout,
                )
            except Exception as e:
                raise _translate_error(e) from e
            return self._parse_response(response)

        return await self._pool.execute(run)

    def _parse_response(self, response: Any) -> LLMTurn:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            feedback = getattr(response, "prompt_feedback", None)
            raise LLMBlockedError(params={"reason": str(getattr(feedback, "block_reason", "empty"))})
        candidate = candidates[0]
        finish = str(getattr(candidate, "finish_reason", "") or "")
        # gemini-2.5+ occasionally emits a broken function call or an empty turn;
        # both are transient — raise ServerError so the pool retries with jitter
        if "MALFORMED_FUNCTION_CALL" in finish:
            raise ServerError(f"malformed function call (finish_reason={finish})")
        turn = LLMTurn()
        content = candidate.content
        for part in (content.parts or []) if content else []:
            if getattr(part, "function_call", None):
                fc = part.function_call
                turn.tool_calls.append(ToolCall(name=fc.name or "", args=dict(fc.args or {})))
            elif getattr(part, "text", None):
                turn.text += part.text
            turn.raw_parts.append(part)
        if not turn.raw_parts and "STOP" not in finish:
            raise ServerError(f"empty model turn (finish_reason={finish or 'unknown'})")
        return turn

    # ---------- structured JSON ----------

    async def generate_json(self, system: str, prompt: str, schema: dict[str, Any] | None = None) -> Any:
        async def run(api_key: str) -> Any:
            client = self._client(api_key)
            config_kwargs: dict[str, Any] = {
                "system_instruction": system,
                "response_mime_type": "application/json",
            }
            if schema:
                config_kwargs["response_schema"] = schema
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=self._model,
                        contents=prompt,
                        config=self._config(**config_kwargs),
                    ),
                    timeout=self._timeout,
                )
            except Exception as e:
                raise _translate_error(e) from e
            text = response.text or ""
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                repaired = extract_json(text)
                if repaired is None:
                    raise LLMParseError(params={"snippet": text[:200]}) from None
                return repaired

        return await self._pool.execute(run)
