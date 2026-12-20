"""Provider runtime state + circuit breaker (from docs/FAILOVER_DESIGN.md)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


class ProviderStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    OPEN = "OPEN"
    DISABLED = "DISABLED"


# Thresholds from docs/FAILOVER_DESIGN.md
FAILURES_TO_OPEN = 3
COOLDOWN_OPEN_S = 60.0
COOLDOWN_DEGRADED_S = 30.0


@dataclass
class ProviderState:
    name: str
    status: ProviderStatus = ProviderStatus.HEALTHY
    failure_count: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""
    last_success_ts: float = 0.0
    quota_hits_today: int = 0

    def is_available(self, now: float | None = None) -> bool:
        """True if provider can be attempted right now."""
        if self.status == ProviderStatus.DISABLED:
            return False
        now = time.time() if now is None else now
        if self.status == ProviderStatus.OPEN and now < self.cooldown_until:
            return False
        return True

    def effective_status(self, now: float | None = None) -> ProviderStatus:
        """Status after checking cooldown expiry (OPEN may auto-recover)."""
        now = time.time() if now is None else now
        if self.status == ProviderStatus.OPEN and now >= self.cooldown_until:
            return ProviderStatus.HEALTHY
        return self.status

    def on_success(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.status = ProviderStatus.HEALTHY
        self.failure_count = 0
        self.cooldown_until = 0.0
        self.last_success_ts = now

    def on_failure(self, reason: str, now: float | None = None) -> None:
        """Transient failure (5xx / timeout / long 429) -> DEGRADED or OPEN."""
        now = time.time() if now is None else now
        self.failure_count += 1
        self.last_error = reason[:200]
        if self.failure_count >= FAILURES_TO_OPEN:
            self.status = ProviderStatus.OPEN
            self.cooldown_until = now + COOLDOWN_OPEN_S
        else:
            self.status = ProviderStatus.DEGRADED
            self.cooldown_until = now + COOLDOWN_DEGRADED_S

    def mark_open(self, cooldown_s: float, reason: str, now: float | None = None) -> None:
        """Force OPEN with explicit cooldown (e.g. 429 quota)."""
        now = time.time() if now is None else now
        self.status = ProviderStatus.OPEN
        self.cooldown_until = now + cooldown_s
        self.last_error = reason[:200]

    def disable(self, reason: str) -> None:
        """Permanent disable (401/402/403) until manual reset."""
        self.status = ProviderStatus.DISABLED
        self.last_error = reason[:200]

    def record_quota_hit(self) -> None:
        self.quota_hits_today += 1

    def reset_daily_quota(self) -> None:
        """At UTC midnight: reset quota counter, reopen quota-OPEN providers."""
        self.quota_hits_today = 0
        if self.status == ProviderStatus.OPEN and "quota" in self.last_error.lower():
            self.status = ProviderStatus.HEALTHY
            self.cooldown_until = 0.0
            self.failure_count = 0
