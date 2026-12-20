"""MockAdapter — scripted responses for tests (no network, no API keys)."""
from __future__ import annotations

from typing import Any

from .base import AdapterResponse, ProviderAdapter


class MockAdapter(ProviderAdapter):
    def __init__(self, name: str, script: list[AdapterResponse]) -> None:
        self.name = name
        self._script = list(script)
        self._index = 0
        self.calls: list[dict[str, Any]] = []

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        self.calls.append(
            {"messages_len": len(messages), "model": model, "timeout_s": timeout_s}
        )
        if self._index >= len(self._script):
            raise RuntimeError(
                f"MockAdapter '{self.name}': script exhausted after "
                f"{len(self._script)} call(s)"
            )
        resp = self._script[self._index]
        self._index += 1
        return resp
