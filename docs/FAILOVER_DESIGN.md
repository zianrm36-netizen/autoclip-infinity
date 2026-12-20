# AI Router — Failover Design

**Version:** 1.0 (M2.2)
**Date:** 2026-12-20
**Status:** DESIGN — implementation in M2.3/M2.4, runtime observability in M3
**Related:** docs/PROVIDER_INVENTORY.md

## Goals

- Automatic failover across 5 free providers (Groq -> Gemini -> Cerebras -> OpenRouter -> HF)
- Zero-cost: no paid fallback; if all providers exhausted, fail cleanly with clear error
- Deterministic: same input + same provider state -> same routing decision
- Observable: every switch logged as JSON (provider, reason, latency, http_status)
- Safe: never retry 4xx that will fail again; never hammer a dead provider
- Termux-friendly: stdlib + requests only (no async runtime needed for v1)

## Non-Goals (v1)

- No parallel racing of providers (sequential chain only)
- No cross-process shared state (in-memory per process; persistence optional in M3)
- No billing/paid tier logic
- No model quality comparison across providers (provider order is static priority)

## Provider State Model

Each provider holds a runtime state:

- HEALTHY      : default. eligible for requests.
- DEGRADED     : recently had a transient failure (5xx/timeout). still eligible, but tried later.
- OPEN         : circuit breaker tripped (too many failures or quota exhausted). skipped.
- DISABLED     : auth/config error (401/402/403) or manual disable. skipped until reset.

State fields tracked per provider (in memory):

- name            : str  ("groq", "gemini", "cerebras", "openrouter", "hf")
- status          : HEALTHY | DEGRADED | OPEN | DISABLED
- failure_count   : int  (consecutive failures)
- cooldown_until  : epoch seconds (0 = none)
- last_error      : str  (last error summary)
- last_success_ts : epoch seconds
- quota_hits_today: int  (count of 429s in current day, optional M3)

## Request Flow (pseudocode)

    function route_call(messages, model_hint=None):
        candidates = providers sorted by priority, filtered:
            skip status == DISABLED
            skip status == OPEN and now < cooldown_until
            include DEGRADED (tried after HEALTHY)
        for provider in candidates:
            for attempt in range(MAX_RETRIES_PER_PROVIDER):
                if provider.status == OPEN and now < cooldown_until:
                    break
                resp = provider.call(messages, model_hint)
                log_json(provider, attempt, resp)
                if resp.ok:
                    provider.on_success()
                    return resp
                action = classify(resp)
                if action == "RETRY_BACKOFF":
                    sleep(backoff(attempt, resp.retry_after))
                    continue
                elif action == "SWITCH_NOW":
                    provider.on_failure(resp)
                    break
                elif action == "DISABLE_PROVIDER":
                    provider.disable(resp)
                    break
                elif action == "FATAL":
                    raise RouterFatal(resp)
        raise AllProvidersExhausted(last_errors)

## Error Classification -> Action

    action mapping (from inventory matrix):
        429 + Retry-After <= 10s     -> RETRY_BACKOFF (same provider)
        429 + Retry-After > 10s      -> SWITCH_NOW   (mark provider OPEN w/ cooldown)
        429 no Retry-After           -> SWITCH_NOW   (mark OPEN, cooldown = 60s)
        5xx / 502 / 503              -> SWITCH_NOW   (mark DEGRADED, cooldown = 30s)
        timeout                      -> RETRY_BACKOFF once, then SWITCH_NOW
        400                          -> FATAL (caller bug, no retry)
        401 / 402 / 403              -> DISABLE_PROVIDER (until manual reset)
        404 model not found          -> SWITCH_NOW (skip model, not provider)
        other 4xx                    -> FATAL (surface error)

## Retry + Backoff Policy

- MAX_RETRIES_PER_PROVIDER = 1 (retry once) for timeouts and short 429
- backoff(attempt, retry_after):
    if retry_after present and <= 10: sleep min(retry_after, 10)
    else: base = 1.5 ** attempt seconds, cap 8s, add jitter +/- 20%
- Circuit breaker thresholds (per provider):
    DEGRADED -> OPEN after 3 consecutive failures, cooldown 60s
    OPEN -> HEALTHY after cooldown expired AND next call succeeds
    DISABLED stays until manual reset (or daily reset for quota)
- Daily quota reset: at UTC midnight, reset quota_hits_today, reopen quota-OPEN providers

## Quota Tracking (v1: in-memory)

- Per provider: quota_hits_today (count of 429s today)
- Persisted to state.json? -> optional in M3 (current: in-memory only, resets on process restart)
- Soft limit warning: log WARN when quota_hits_today >= 3 (provider may be exhausted)
- NO proactive quota probing in v1; rely on 429 responses


## Logging Schema (JSON, one line per event)

Fields per log entry:

- ts              : ISO8601 UTC string
- event           : "call_start" | "call_ok" | "call_fail" | "switch" | "disable" | "cooldown" | "fatal"
- provider        : str  ("groq" | "gemini" | "cerebras" | "openrouter" | "hf")
- attempt         : int  (0-based within provider)
- http_status     : int  | null
- latency_ms      : int
- action          : str  ("RETRY_BACKOFF" | "SWITCH_NOW" | "DISABLE_PROVIDER" | "FATAL" | "OK")
- reason          : str  (short reason, e.g. "rate_limit", "quota", "timeout", "auth_error")
- retry_after_s   : float | null
- error_summary   : str  (truncated 200 chars, no secrets)
- provider_status_after : str  (HEALTHY | DEGRADED | OPEN | DISABLED)

Invariant: NEVER log full API keys or full prompts. Log prompt length only.

## Config Format (v1)

Env vars (loaded via os.environ, .env optional in Termux):

- GROQ_API_KEY, GEMINI_API_KEY, CEREBRAS_API_KEY, OPENROUTER_API_KEY, HF_API_TOKEN
- AI_ROUTER_ORDER        : comma list, default "groq,gemini,cerebras,openrouter,hf"
- AI_ROUTER_MAX_RETRIES  : int, default 1
- AI_ROUTER_TIMEOUT_S    : float, default 20
- AI_ROUTER_LOG_JSON     : "1" to force JSON logs, "0" for human, default "1"

Provider registry (in code, per provider): name, base_url, adapter class, default model, auth env var name.

## Test Cases (for M3 validation)

T1 happy path        : Groq responds 200 -> returns result, 1 log "call_ok"
T2 429 short wait    : Groq 429 + Retry-After: 2 -> sleeps 2s, retries once, succeeds
T3 429 long wait     : Groq 429 + Retry-After: 60 -> marks Groq OPEN, switch to Gemini, succeeds
T4 429 no header     : Groq 429 no Retry-After -> marks Groq OPEN 60s, switch, succeeds
T5 500 server error  : Groq 500 -> DEGRADED, switch, succeeds
T6 timeout           : Groq timeout -> retry once, timeout again -> switch, succeeds
T7 401 auth fail     : Groq 401 -> DISABLED, switch, succeeds (Groq skipped on next call)
T8 400 bad request   : Groq 400 -> FATAL, no retry, no switch
T9 all exhausted     : all 5 fail 429 -> AllProvidersExhausted, error message lists 5 reasons
T10 cooldown expiry  : Groq OPEN 60s -> after 60s, next call tries Groq again
T11 circuit breaker  : Groq DEGRADED 3x in a row -> OPEN 60s (not tried until cooldown)
T12 daily reset      : after UTC midnight, quota_hits reset, OPEN quota providers reopened
