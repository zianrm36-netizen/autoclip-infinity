"""Router config from env vars (from docs/FAILOVER_DESIGN.md)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_ORDER = ("groq", "gemini", "openrouter", "zai")
DEFAULT_MAX_RETRIES = 1
DEFAULT_TIMEOUT_S = 20.0


@dataclass
class RouterConfig:
    order: list[str] = field(default_factory=lambda: list(DEFAULT_ORDER))
    max_retries: int = DEFAULT_MAX_RETRIES
    timeout_s: float = DEFAULT_TIMEOUT_S
    log_json: bool = True
    log_file: str | None = None

    @classmethod
    def from_env(cls) -> "RouterConfig":
        order_raw = os.environ.get("AI_ROUTER_ORDER", "").strip()
        order = [p.strip() for p in order_raw.split(",") if p.strip()] or list(DEFAULT_ORDER)

        max_retries = int(os.environ.get("AI_ROUTER_MAX_RETRIES", DEFAULT_MAX_RETRIES))
        timeout_s = float(os.environ.get("AI_ROUTER_TIMEOUT_S", DEFAULT_TIMEOUT_S))
        log_json = os.environ.get("AI_ROUTER_LOG_JSON", "1") != "0"
        log_file_env = os.environ.get("AI_ROUTER_LOG_FILE", "").strip()
        log_file = None if (not log_file_env or log_file_env.lower() == "none") else log_file_env

        return cls(order=order, max_retries=max_retries, timeout_s=timeout_s, log_json=log_json, log_file=log_file)
