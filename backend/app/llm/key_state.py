"""Per-key state machine.

ACTIVE ──429──────────────► COOLING(exponential backoff)
ACTIVE ──daily quota──────► EXHAUSTED(until quota reset)
ACTIVE ──401/403──────────► DEAD (manual reset only)
ACTIVE ──5x consecutive 5xx► COOLING(60s)
COOLING/EXHAUSTED ──timer─► ACTIVE
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum

from app.llm.rate_limits import KeyRateCounters

COOLDOWN_BASE_S = 15.0
COOLDOWN_MAX_S = 300.0
SERVER_ERROR_THRESHOLD = 5
DAILY_EXHAUST_FALLBACK_S = 3600.0  # if quota reset time unknown, retry in an hour


class KeyStatus(StrEnum):
    ACTIVE = "active"
    COOLING = "cooling"
    EXHAUSTED = "exhausted"
    DEAD = "dead"


@dataclass
class ApiKey:
    key: str
    index: int
    counters: KeyRateCounters
    status: KeyStatus = KeyStatus.ACTIVE
    unavailable_until: float = 0.0  # monotonic deadline for COOLING/EXHAUSTED
    consecutive_429: int = 0
    consecutive_5xx: int = 0
    last_used_at: float = 0.0
    total_requests: int = 0
    total_failures: int = 0

    @property
    def masked(self) -> str:
        return f"key#{self.index:02d}(…{self.key[-4:]})" if len(self.key) >= 4 else f"key#{self.index:02d}"

    def _refresh(self) -> None:
        if self.status in (KeyStatus.COOLING, KeyStatus.EXHAUSTED) and time.monotonic() >= self.unavailable_until:
            self.status = KeyStatus.ACTIVE

    def is_available(self) -> bool:
        self._refresh()
        return self.status == KeyStatus.ACTIVE and self.counters.has_headroom()

    def seconds_until_available(self) -> float:
        self._refresh()
        if self.status == KeyStatus.DEAD:
            return float("inf")
        wait = 0.0
        if self.status in (KeyStatus.COOLING, KeyStatus.EXHAUSTED):
            wait = max(wait, self.unavailable_until - time.monotonic())
        return max(wait, self.counters.seconds_until_headroom())

    # ---- outcome reporting ----

    def on_success(self, tokens: int = 0) -> None:
        self.consecutive_429 = 0
        self.consecutive_5xx = 0
        self.counters.record_request(tokens)
        self.total_requests += 1
        self.last_used_at = time.monotonic()

    def on_rate_limited(self, retry_after_s: float | None, daily: bool = False) -> None:
        self.total_requests += 1
        self.total_failures += 1
        self.counters.record_request()
        if daily:
            self.status = KeyStatus.EXHAUSTED
            self.unavailable_until = time.monotonic() + (retry_after_s or DAILY_EXHAUST_FALLBACK_S)
            return
        self.consecutive_429 += 1
        backoff = min(COOLDOWN_MAX_S, COOLDOWN_BASE_S * (2 ** (self.consecutive_429 - 1)))
        wait = retry_after_s if retry_after_s is not None else backoff
        self.status = KeyStatus.COOLING
        self.unavailable_until = time.monotonic() + wait

    def on_auth_error(self) -> None:
        self.total_failures += 1
        self.status = KeyStatus.DEAD

    def on_server_error(self) -> None:
        self.total_requests += 1
        self.total_failures += 1
        self.consecutive_5xx += 1
        if self.consecutive_5xx >= SERVER_ERROR_THRESHOLD:
            self.status = KeyStatus.COOLING
            self.unavailable_until = time.monotonic() + 60.0
            self.consecutive_5xx = 0

    def snapshot(self) -> dict:
        self._refresh()
        return {
            "key": self.masked,
            "status": self.status.value,
            "rpm_used": self.counters.rpm.count(),
            "rpm_limit": self.counters.rpm_limit,
            "rpd_used": self.counters.rpd.count(),
            "rpd_limit": self.counters.rpd_limit,
            "requests": self.total_requests,
            "failures": self.total_failures,
            "available_in_s": (
                None
                if self.status == KeyStatus.DEAD
                else round(max(0.0, self.seconds_until_available()), 1)
            ),
        }
