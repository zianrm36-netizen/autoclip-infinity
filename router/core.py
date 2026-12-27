"""AIClipRouter — bounded provider failover orchestrator."""
from __future__ import annotations

import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.provider_intelligence import (
    MAX_PROVIDER_ATTEMPTS,
    build_provider_plan,
    classify_provider_outcome,
)
from .adapters.base import AdapterResponse, ProviderAdapter
from .config import RouterConfig
from .errors import AllProvidersExhausted, RouterFatal
from .logging_json import log_event, now_ms, set_log_file
from .persistence import load_state, save_state
from .state import ProviderState, ProviderStatus

MAX_RETRY_AFTER_S = 10.0
OPEN_COOLDOWN_QUOTA_S = 60.0
BACKOFF_BASE = 1.5
BACKOFF_CAP_S = 8.0
JITTER_FRACTION = 0.2


def backoff_s(attempt: int, retry_after_s: float | None = None) -> float:
    if retry_after_s is not None and retry_after_s <= MAX_RETRY_AFTER_S:
        return max(0.0, retry_after_s)
    base = min(BACKOFF_BASE ** attempt, BACKOFF_CAP_S)
    jitter = base * JITTER_FRACTION * (random.random() * 2 - 1)
    return max(0.0, base + jitter)


def classify_response(resp: AdapterResponse) -> str:
    """Map AdapterResponse to action per router retry policy."""
    if resp.ok:
        return "OK"
    status = resp.http_status
    if status is None or resp.reason == "empty_response":
        return "RETRY_BACKOFF"
    if status == 429:
        if resp.retry_after_s is not None and resp.retry_after_s <= MAX_RETRY_AFTER_S:
            return "RETRY_BACKOFF"
        return "SWITCH_NOW"
    if status in (401, 402, 403):
        return "DISABLE_PROVIDER"
    if status in (502, 503, 504):
        return "RETRY_BACKOFF"
    if status == 404 or 500 <= status < 600:
        return "SWITCH_NOW"
    if 400 <= status < 500:
        return "FATAL"
    return "SWITCH_NOW"


class AIClipRouter:
    """Failover orchestrator with a global, hard-capped provider-call budget."""

    def __init__(
        self,
        adapters: dict[str, ProviderAdapter],
        config: RouterConfig | None = None,
        states: dict[str, ProviderState] | None = None,
        state_path: str | Path | None = None,
    ) -> None:
        self.adapters = adapters
        self.config = config or RouterConfig.from_env()
        if self.config.log_file:
            set_log_file(self.config.log_file)
        self.state_path = Path(state_path) if state_path is not None else None
        if states is not None:
            self.states: dict[str, ProviderState] = states
        elif self.state_path is not None:
            loaded = load_state(self.state_path)
            self.states = {name: loaded.get(name, ProviderState(name=name)) for name in adapters}
        else:
            self.states = {name: ProviderState(name=name) for name in adapters}
        for name in self.config.order:
            if name not in adapters:
                raise RouterFatal(f"config order references unknown adapter: {name}")

    def _persist(self) -> None:
        if self.state_path is not None:
            try:
                save_state(self.state_path, self.states)
            except OSError as exc:
                log_event("persist_error", error=str(exc)[:200])

    def _sorted_candidates(self, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        healthy: list[str] = []
        degraded: list[str] = []
        for name in self.config.order:
            st = self.states.get(name)
            if st is None or not st.is_available(now):
                continue
            if st.effective_status(now) == ProviderStatus.HEALTHY:
                healthy.append(name)
            else:
                degraded.append(name)
        return healthy + degraded

    def maybe_daily_reset(self, today: str | None = None) -> int:
        if today is None:
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        reset_count = 0
        for st in self.states.values():
            prev = st.last_reset_day
            if prev != today:
                st.reset_daily_quota(today)
                if prev != "":
                    reset_count += 1
        if reset_count > 0:
            log_event("daily_reset", day=today, reset_count=reset_count)
        return reset_count

    def route_call(
        self,
        messages: list[dict[str, Any]],
        model_hint: str | None = None,
    ) -> AdapterResponse:
        self.maybe_daily_reset()
        try:
            return self._route_call_inner(messages, model_hint)
        finally:
            self._persist()

    def _route_call_inner(
        self,
        messages: list[dict[str, Any]],
        model_hint: str | None = None,
    ) -> AdapterResponse:
        available = self._sorted_candidates()
        if not available:
            raise AllProvidersExhausted(["no available providers (all disabled/open)"])

        # Phase 25 provider intelligence now governs runtime ordering and applies
        # one global attempt budget across all providers, not per-provider budgets.
        plan = build_provider_plan(
            configured=available,
            order=available,
            max_attempts=MAX_PROVIDER_ATTEMPTS,
        )
        candidates = plan["next_candidates"]
        remaining_calls = plan["attempt_budget"]
        log_event(
            "provider_plan",
            candidates=candidates,
            attempt_budget=remaining_calls,
            provider_calls_executed=0,
        )

        failures: list[str] = []
        calls_executed = 0
        for name in candidates:
            if remaining_calls <= 0:
                break
            st = self.states[name]
            adapter = self.adapters[name]
            provider_attempt_limit = min(self.config.max_retries + 1, remaining_calls)
            for attempt in range(provider_attempt_limit):
                if remaining_calls <= 0 or not st.is_available():
                    break
                started_ms = now_ms()
                log_event("call_start", provider=name, attempt=attempt, model=model_hint)
                try:
                    resp = adapter.call(messages, model=model_hint, timeout_s=self.config.timeout_s)
                except Exception as exc:
                    resp = AdapterResponse(
                        ok=False,
                        http_status=None,
                        reason=f"adapter_exception: {type(exc).__name__}",
                        latency_ms=now_ms() - started_ms,
                    )
                remaining_calls -= 1
                calls_executed += 1
                elapsed_ms = resp.latency_ms or (now_ms() - started_ms)
                # HTTP 200 is not a successful AI result when the model returns
                # an empty/whitespace-only body. Treat it as provider failure so
                # the global router can move on to another configured AI.
                if resp.ok and (
                    not isinstance(resp.content, str) or not resp.content.strip()
                ):
                    resp.ok = False
                    resp.reason = "empty_response"
                action = classify_response(resp)
                outcome = classify_provider_outcome(
                    resp.http_status,
                    timed_out=(resp.reason == "timeout"),
                )
                if action == "OK":
                    st.on_success()
                    log_event(
                        "call_ok", provider=name, attempt=attempt,
                        http_status=resp.http_status, latency_ms=elapsed_ms,
                        action="OK", provider_status_after=st.status.value,
                        provider_calls_executed=calls_executed,
                    )
                    return resp

                failures.append(f"{name}: {resp.reason or ('http ' + str(resp.http_status))}")
                if action == "RETRY_BACKOFF":
                    wait = backoff_s(attempt, resp.retry_after_s)
                    log_event(
                        "call_fail", provider=name, attempt=attempt,
                        http_status=resp.http_status, latency_ms=elapsed_ms,
                        action=action, outcome_category=outcome["category"],
                        reason=resp.reason, retry_after_s=resp.retry_after_s,
                        error_summary=(resp.reason or "")[:200],
                        provider_status_after=st.status.value,
                        remaining_provider_calls=remaining_calls,
                    )
                    if attempt + 1 < provider_attempt_limit and remaining_calls > 0:
                        log_event("backoff", provider=name, attempt=attempt, wait_s=wait)
                        time.sleep(wait)
                        continue
                    st.on_failure(resp.reason or "retries_exhausted")
                    log_event("switch", provider=name, reason="retries_exhausted",
                              provider_status_after=st.status.value)
                    break

                if action == "SWITCH_NOW":
                    if resp.http_status == 429:
                        cooldown = resp.retry_after_s if resp.retry_after_s is not None else OPEN_COOLDOWN_QUOTA_S
                        st.mark_open(cooldown, resp.reason or "quota")
                        st.record_quota_hit()
                    else:
                        st.on_failure(resp.reason or "server_error")
                    log_event(
                        "switch", provider=name, attempt=attempt,
                        http_status=resp.http_status, latency_ms=elapsed_ms,
                        action=action, outcome_category=outcome["category"],
                        reason=resp.reason, provider_status_after=st.status.value,
                    )
                    break

                if action == "DISABLE_PROVIDER":
                    st.disable(resp.reason or "auth_error")
                    log_event(
                        "disable", provider=name, attempt=attempt,
                        http_status=resp.http_status, latency_ms=elapsed_ms,
                        action=action, outcome_category=outcome["category"],
                        provider_status_after=st.status.value,
                    )
                    break

                if action == "FATAL":
                    log_event(
                        "fatal", provider=name, attempt=attempt,
                        http_status=resp.http_status, latency_ms=elapsed_ms,
                        action=action, outcome_category=outcome["category"],
                    )
                    raise RouterFatal(f"{name}: request rejected (http={resp.http_status})")

        log_event("provider_plan_exhausted", provider_calls_executed=calls_executed,
                  attempt_budget=plan["attempt_budget"])
        raise AllProvidersExhausted(failures)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            name: {
                "status": st.status.value,
                "failure_count": st.failure_count,
                "quota_hits_today": st.quota_hits_today,
                "last_error": st.last_error,
            }
            for name, st in self.states.items()
        }
