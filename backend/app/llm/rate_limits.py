"""Sliding-window rate counters for one API key (RPM / RPD / TPM)."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field


def _now() -> float:
    return time.monotonic()


@dataclass
class SlidingWindow:
    """Counts events inside a rolling window of `period` seconds."""

    period: float
    events: deque[tuple[float, int]] = field(default_factory=deque)  # (ts, weight)
    total: int = 0

    def _evict(self) -> None:
        cutoff = _now() - self.period
        while self.events and self.events[0][0] < cutoff:
            _, w = self.events.popleft()
            self.total -= w

    def add(self, weight: int = 1) -> None:
        self._evict()
        self.events.append((_now(), weight))
        self.total += weight

    def count(self) -> int:
        self._evict()
        return self.total

    def seconds_until_below(self, limit: int) -> float:
        """How long until the window drops under `limit`. 0 when already under."""
        self._evict()
        if self.total < limit:
            return 0.0
        overflow = self.total - limit + 1
        acc = 0
        for ts, w in self.events:
            acc += w
            if acc >= overflow:
                return max(0.0, ts + self.period - _now())
        return self.period


@dataclass
class KeyRateCounters:
    rpm_limit: int
    rpd_limit: int
    tpm_limit: int
    rpm: SlidingWindow = field(default_factory=lambda: SlidingWindow(60.0))
    rpd: SlidingWindow = field(default_factory=lambda: SlidingWindow(86_400.0))
    tpm: SlidingWindow = field(default_factory=lambda: SlidingWindow(60.0))

    def has_headroom(self) -> bool:
        return (
            self.rpm.count() < self.rpm_limit
            and self.rpd.count() < self.rpd_limit
            and self.tpm.count() < self.tpm_limit
        )

    def seconds_until_headroom(self) -> float:
        return max(
            self.rpm.seconds_until_below(self.rpm_limit),
            self.rpd.seconds_until_below(self.rpd_limit),
            self.tpm.seconds_until_below(self.tpm_limit),
        )

    def record_request(self, tokens: int = 0) -> None:
        self.rpm.add()
        self.rpd.add()
        if tokens:
            self.tpm.add(tokens)
