"""Router exceptions (from docs/FAILOVER_DESIGN.md)."""
from __future__ import annotations


class RouterError(Exception):
    """Base for all router errors."""


class RouterFatal(RouterError):
    """Non-retryable error (e.g. HTTP 400 bad request)."""


class AllProvidersExhausted(RouterError):
    """Every provider in the chain failed."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        msg = f"all providers exhausted ({len(reasons)} failures)"
        if reasons:
            msg += ": " + "; ".join(reasons)
        super().__init__(msg)


class ProviderCallError(RouterError):
    """Wraps one provider HTTP/network failure."""

    def __init__(
        self,
        provider: str,
        http_status: int | None,
        reason: str,
        retry_after_s: float | None = None,
        latency_ms: int = 0,
    ) -> None:
        self.provider = provider
        self.http_status = http_status
        self.reason = reason
        self.retry_after_s = retry_after_s
        self.latency_ms = latency_ms
        super().__init__(
            f"{provider}: {reason} (http={http_status}, "
            f"retry_after={retry_after_s}s, latency={latency_ms}ms)"
        )
