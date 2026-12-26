"""AUTOCLIP AI Supervisor: safe, advisory-first pipeline recovery decisions.

The supervisor never executes shell commands, claims queue tasks, renders media,
or writes to Google Drive. It returns a bounded recommendation for the caller.
"""
from __future__ import annotations

import json
import re
from typing import Any

MAX_QUOTA_WAIT_SECONDS = 300
MAX_ERROR_CHARS = 500
ALLOWED_ACTIONS = {
    "continue",
    "retry_stage",
    "resume_checkpoint",
    "wait_for_quota",
    "stop_and_report",
}


def _clean_error(value: Any) -> str:
    text = str(value or "")
    # Redact credential assignments and common provider/GitHub token shapes.
    text = re.sub(
        r"(?i)\b(api[_-]?key|token|authorization)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+",
        r"\1=[REDACTED]",
        text,
    )
    text = re.sub(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [REDACTED]", text)
    text = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|ya29\.[A-Za-z0-9._-]+)\b", "[REDACTED]", text)
    # Query strings often contain signed URLs or access tokens.
    text = re.sub(r"https?://[^\s?]+\?[^\s]+", "[URL REDACTED]", text)
    return text[:MAX_ERROR_CHARS]

def decide_recovery(event: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic, fail-closed recovery plan from a pipeline event."""
    if not isinstance(event, dict):
        raise TypeError("event must be an object")

    stage = str(event.get("stage") or "unknown")[:80]
    status = str(event.get("status") or "unknown").lower()
    error = _clean_error(event.get("error"))
    retry_count = event.get("retry_count", 0)
    max_retries = event.get("max_retries", 2)
    checkpoint_available = event.get("checkpoint_available") is True
    retry_after = event.get("retry_after_seconds", 0)

    if (isinstance(retry_count, bool) or not isinstance(retry_count, int)
            or isinstance(max_retries, bool) or not isinstance(max_retries, int)
            or retry_count < 0 or max_retries < 0):
        raise ValueError("retry counters must be non-negative integers")

    if status in {"success", "completed", "ok"}:
        action, reason, wait = "continue", "stage_completed", 0
    elif status in {"rate_limited", "quota_exhausted", "429"}:
        if isinstance(retry_after, bool) or not isinstance(retry_after, (int, float)) or retry_after < 0:
            retry_after = 0
        wait = min(int(retry_after), MAX_QUOTA_WAIT_SECONDS)
        action, reason = "wait_for_quota", "provider_quota_or_rate_limit"
    elif status in {"unauthorized", "forbidden", "invalid_request", "fatal"}:
        action, reason, wait = "stop_and_report", "non_retryable_provider_or_request_error", 0
    elif status in {"timeout", "transient_error", "server_error", "network_error", "failed"}:
        if retry_count >= max_retries:
            action, reason, wait = "stop_and_report", "retry_budget_exhausted", 0
        elif checkpoint_available:
            action, reason, wait = "resume_checkpoint", "transient_failure_checkpoint_available", 0
        else:
            action, reason, wait = "retry_stage", "transient_failure_no_checkpoint", 0
    else:
        action, reason, wait = "stop_and_report", "unknown_status_fail_closed", 0

    return {
        "stage": stage,
        "action": action,
        "reason_code": reason,
        "retry_count": retry_count,
        "max_retries": max_retries,
        "wait_seconds": wait,
        "checkpoint_available": checkpoint_available,
        "error_summary": error,
        "execution_authorized": False,
        "drive_write_authorized": False,
    }


def ask_ai_assistant(router: Any, event: dict[str, Any], decision: dict[str, Any]) -> dict[str, str]:
    """Ask the existing free-provider router for human-readable advice only.

    The model may explain the issue but cannot override the deterministic action.
    Any provider, parsing, or schema failure degrades to a safe local explanation.
    """
    fallback = {
        "assistant_summary": f"Stage {decision['stage']}: {decision['reason_code']}.",
        "assistant_advice": f"Recommended action: {decision['action']}.",
        "assistant_provider": "local_fallback",
    }
    if router is None:
        return fallback

    safe_event = {
        "stage": decision["stage"],
        "status": str(event.get("status") or "unknown")[:40],
        "error": decision["reason_code"],
        "retry_count": decision["retry_count"],
        "max_retries": decision["max_retries"],
        "checkpoint_available": decision["checkpoint_available"],
    }
    prompt = (
        "You are the advisory assistant for AUTOCLIP INFINITY. Explain this pipeline "
        "event briefly and suggest safe operator guidance. Do not invent actions, "
        "do not ask for secrets, and do not suggest bypassing approvals. The recovery "
        "action is fixed by policy and cannot be changed. Return only JSON with "
        "string fields summary and advice (each max 240 characters). Event: "
        + json.dumps(safe_event, ensure_ascii=False)
        + " Fixed policy action: " + decision["action"]
    )
    try:
        response = router.route_call([{"role": "user", "content": prompt}])
        if not getattr(response, "ok", False):
            return fallback
        raw = (getattr(response, "content", "") or "").strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return fallback
        parsed = json.loads(raw[start:end + 1])
        summary, advice = parsed.get("summary"), parsed.get("advice")
        if not isinstance(summary, str) or not isinstance(advice, str):
            return fallback
        return {
            "assistant_summary": summary[:240],
            "assistant_advice": advice[:240],
            "assistant_provider": "ai_router",
        }
    except Exception:
        return fallback


def supervise_event(event: dict[str, Any], router: Any = None) -> dict[str, Any]:
    """Combine deterministic policy and optional AI explanation."""
    decision = decide_recovery(event)
    decision.update(ask_ai_assistant(router, event, decision))
    # Reassert safety invariants after all advisory processing.
    decision["execution_authorized"] = False
    decision["drive_write_authorized"] = False
    return decision
