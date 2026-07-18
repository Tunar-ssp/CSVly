"""KeyPool: rotation, retry-with-next-key, and failure accounting for N keys."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from app.errors import AllKeysExhaustedError, LLMError, NoValidKeysError
from app.llm.key_state import ApiKey, KeyStatus
from app.llm.rate_limits import KeyRateCounters

log = logging.getLogger(__name__)

T = TypeVar("T")


class RateLimitedError(Exception):
    """Raised by the request function to signal a 429 for this key."""

    def __init__(self, retry_after_s: float | None = None, daily: bool = False):
        self.retry_after_s = retry_after_s
        self.daily = daily


class AuthError(Exception):
    """401/403 — the key itself is invalid."""


class ServerError(Exception):
    """5xx / transient model-side failure."""


class KeyPool:
    def __init__(self, keys: list[str], rpm_limit: int, rpd_limit: int, tpm_limit: int):
        if not keys:
            raise ValueError("KeyPool needs at least one Gemini API key (set GEMINI_KEYS).")
        self._keys = [
            ApiKey(key=k, index=i, counters=KeyRateCounters(rpm_limit, rpd_limit, tpm_limit))
            for i, k in enumerate(keys)
        ]
        self._lock = asyncio.Lock()

    # ---------- selection ----------

    async def acquire(self) -> ApiKey:
        async with self._lock:
            available = [k for k in self._keys if k.is_available()]
            if not available:
                if all(k.status == KeyStatus.DEAD for k in self._keys):
                    raise NoValidKeysError()
                raise AllKeysExhaustedError(self._earliest_available_s())
            # least-recently-used spreads load across the whole pool
            chosen = min(available, key=lambda k: k.last_used_at)
            chosen.last_used_at = time.monotonic()
            return chosen

    def _earliest_available_s(self) -> float:
        waits = [k.seconds_until_available() for k in self._keys if k.status != KeyStatus.DEAD]
        return min(waits) if waits else float("inf")

    # ---------- retry driver ----------

    async def execute(
        self,
        fn: Callable[[str], Awaitable[T]],
        *,
        max_key_attempts: int = 5,
        max_server_retries: int = 2,
    ) -> T:
        """Run `fn(api_key)` with automatic key rotation.

        429 → next key immediately. 5xx → retry same key with jitter, then next.
        Auth error → mark key DEAD, next key. All keys unavailable → AllKeysExhaustedError.
        """
        attempts = min(max_key_attempts, len(self._keys))
        tried: set[int] = set()
        last_error: Exception | None = None

        for _ in range(attempts):
            key = await self.acquire()
            if key.index in tried and len(tried) < len(self._keys):
                continue
            tried.add(key.index)
            server_retries = 0
            while True:
                try:
                    result = await fn(key.key)
                    key.on_success()
                    return result
                except RateLimitedError as e:
                    log.info("%s rate-limited (daily=%s)", key.masked, e.daily)
                    key.on_rate_limited(e.retry_after_s, daily=e.daily)
                    last_error = e
                    break  # next key
                except AuthError as e:
                    log.warning("%s invalid — marking DEAD", key.masked)
                    key.on_auth_error()
                    last_error = e
                    break
                except ServerError as e:
                    key.on_server_error()
                    last_error = e
                    server_retries += 1
                    if server_retries > max_server_retries:
                        break
                    await asyncio.sleep(0.5 * server_retries + random.random() * 0.5)

        if isinstance(last_error, AuthError) and all(k.status == KeyStatus.DEAD for k in self._keys):
            raise NoValidKeysError()
        if isinstance(last_error, RateLimitedError) or last_error is None:
            raise AllKeysExhaustedError(self._earliest_available_s())
        raise LLMError(params={"reason": type(last_error).__name__})

    # ---------- introspection ----------

    def record_tokens(self, api_key: str, tokens: int) -> None:
        for k in self._keys:
            if k.key == api_key:
                k.counters.tpm.add(tokens)
                break

    def snapshot(self) -> dict:
        keys = [k.snapshot() for k in self._keys]
        return {
            "total": len(keys),
            "active": sum(1 for k in self._keys if k.is_available()),
            "dead": sum(1 for k in self._keys if k.status == KeyStatus.DEAD),
            "keys": keys,
        }
