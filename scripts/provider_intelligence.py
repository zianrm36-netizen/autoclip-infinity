"""Bounded, credential-safe provider planning for AUTOCLIP AI Supervisor.

This module inspects only whether provider credentials are configured. It never
reads, returns, logs, or transmits credential values and never makes API calls.
"""
from __future__ import annotations

import os
from typing import Any

PROVIDER_ENV = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "zai": "ZAI_API_KEY",
}
DEFAULT_ORDER = ("groq", "gemini", "openrouter", "zai")
MAX_PROVIDER_ATTEMPTS = 4


def configured_providers(env: dict[str, str] | None = None) -> list[str]:
    """Return configured provider names; never expose credential contents."""
    source = os.environ if env is None else env
    return [name for name in DEFAULT_ORDER if bool(str(source.get(PROVIDER_ENV[name], "")).strip())]


def build_provider_plan(
    *,
    configured: list[str],
    order: list[str] | tuple[str, ...] = DEFAULT_ORDER,
    attempted: list[str] | tuple[str, ...] = (),
    disabled: list[str] | tuple[str, ...] = (),
    max_attempts: int = MAX_PROVIDER_ATTEMPTS,
) -> dict[str, Any]:
    """Build a deterministic failover order without invoking any provider."""
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 0:
        raise ValueError("max_attempts must be a non-negative integer")
    known = set(PROVIDER_ENV)
    if any(name not in known for name in [*configured, *order, *attempted, *disabled]):
        raise ValueError("unknown provider name")
    configured_set = set(configured)
    excluded = set(attempted) | set(disabled)
    candidates = [name for name in order if name in configured_set and name not in excluded]
    candidates = list(dict.fromkeys(candidates))[:min(max_attempts, MAX_PROVIDER_ATTEMPTS)]
    return {
        "provider_order": list(order),
        "configured_providers": [name for name in DEFAULT_ORDER if name in configured_set],
        "attempted_providers": list(dict.fromkeys(attempted)),
        "disabled_providers": list(dict.fromkeys(disabled)),
        "next_candidates": candidates,
        "attempt_budget": min(max_attempts, MAX_PROVIDER_ATTEMPTS),
        "provider_calls_executed": 0,
    }


def classify_provider_outcome(http_status: int | None, *, timed_out: bool = False) -> dict[str, Any]:
    """Classify a provider result into a bounded next-step hint."""
    if not isinstance(timed_out, bool):
        raise ValueError("timed_out must be boolean")
    if timed_out:
        category, action = "timeout", "try_next_provider"
    elif http_status is None:
        category, action = "network_error", "try_next_provider"
    elif isinstance(http_status, bool) or not isinstance(http_status, int):
        raise ValueError("http_status must be an integer or None")
    elif 200 <= http_status < 300:
        category, action = "success", "accept_response"
    elif http_status == 429:
        category, action = "rate_limited", "cooldown_then_try_next"
    elif http_status in (401, 402, 403):
        category, action = "provider_auth_or_access_error", "disable_provider_and_try_next"
    elif http_status == 404 or 500 <= http_status < 600:
        category, action = "provider_unavailable", "try_next_provider"
    elif 400 <= http_status < 500:
        category, action = "request_error", "stop_and_report"
    else:
        category, action = "unexpected_response", "stop_and_report"
    return {
        "category": category,
        "recommended_action": action,
        "provider_calls_executed": 0,
        "execution_authorized": False,
        "drive_write_authorized": False,
    }
