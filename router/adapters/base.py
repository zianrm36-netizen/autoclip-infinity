"""Provider adapter abstract base + response type."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AdapterResponse:
    ok: bool
    content: str | None = None
    http_status: int | None = None
    reason: str = ""
    retry_after_s: float | None = None
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class ProviderAdapter(ABC):
    name: str

    @abstractmethod
    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        """Perform one LLM call. MUST NOT raise on network/HTTP error:
        catch and return AdapterResponse(ok=False, ...)."""
        raise NotImplementedError


def ok_response(content: str, latency_ms: int = 0, **raw: Any) -> AdapterResponse:
    return AdapterResponse(
        ok=True,
        content=content,
        http_status=200,
        latency_ms=latency_ms,
        raw=dict(raw),
    )


def error_response(
    http_status: int | None,
    reason: str,
    retry_after_s: float | None = None,
    latency_ms: int = 0,
) -> AdapterResponse:
    return AdapterResponse(
        ok=False,
        http_status=http_status,
        reason=reason,
        retry_after_s=retry_after_s,
        latency_ms=latency_ms,
    )
