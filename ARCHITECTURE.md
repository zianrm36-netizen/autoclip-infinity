# AUTOCLIP INFINITY — Architecture

**Version:** v1.0
**Last Updated:** 2026-12-20
**Related:** [README.md](README.md), [RUNBOOK.md](RUNBOOK.md), [MASTER_PLAN.md](MASTER_PLAN.md)

## System Overview

Cloud-only architecture:

    Google Drive INPUT
           |
           v
    GitHub Actions (cloud compute)
           |
           +--> Whisper transcription
           +--> Story Analyzer / HARP v3.2
           +--> Optional free-provider AI verification
           +--> FFmpeg rendering
           |
           v
    Google Drive OUTPUT/{job_id}/PIPELINE

**Design principles:**
1. **No Termux dependency** — no phone-side scripts or processing are required.
2. **Cloud = all compute** — GitHub Actions executes Python, Whisper, and FFmpeg.
3. **Drive = scoped storage bridge** — workflows use the dedicated `AUTOCLIP_INFINITY` root only.
4. **Free AI only** — Groq, Gemini, and OpenRouter are optional; heuristic fallback remains available.
5. **Safe output behavior** — read-only preflight checks quota and required folders; existing job IDs are rejected to prevent overwrites.

## End-to-End Data Flow

1. Upload a source video to `AUTOCLIP_INFINITY/INPUT/`.
2. Manually dispatch `AUTOCLIP INFINITY FULL PIPELINE` from GitHub Actions with an exact filename, unique job ID, and language.
3. The cloud workflow checks OAuth access, Drive quota, INPUT, OUTPUT, and job-ID collision before processing.
4. GitHub Actions downloads the source, extracts audio, transcribes with Whisper Large-v3-Turbo, analyzes transcript segments with Story Analyzer v3.2, optionally verifies candidates through the AI Router, and renders vertical clips.
5. The workflow uploads reports and clips to `AUTOCLIP_INFINITY/OUTPUT/{job_id}/PIPELINE/`.
6. A short-lived GitHub Actions artifact is also retained for troubleshooting.

## AI Router Architecture

The router (`router/`) is the heart of AI reliability. It handles 3 free providers with automatic failover.

### Provider Chain

    Primary     Fallback 1     Fallback 2
    ───────     ──────────     ──────────
    Groq    →   Gemini     →   OpenRouter

Order controlled by env `AI_ROUTER_ORDER` (default: `groq,gemini,openrouter`).

### Provider State Machine

    ┌──────────┐  transient fail   ┌──────────┐  3x consecutive   ┌──────┐
    │ HEALTHY  │──────────────────▶│ DEGRADED │──────────────────▶│ OPEN │
    └──────────┘                   └──────────┘                   └──────┘
         ▲                              │                            │
         │                              │ success                    │ cooldown expired
         │                              ▼                            │ + next success
         └──────────────────────────────────────────────────────────┘

    ┌──────────┐
    │ DISABLED │  ◀── 401/402/403 (auth/credits) — manual reset only
    └──────────┘

- **HEALTHY** — normal, eligible for requests
- **DEGRADED** — recent transient failure, still eligible (tried after HEALTHY)
- **OPEN** — circuit breaker tripped, skipped until cooldown expires
- **DISABLED** — permanent failure (auth/credits), requires manual reset

### Error Classification Matrix

| HTTP Status | Action |
|---|---|
| 200 | OK — return result |
| 429 + Retry-After ≤ 10s | RETRY_BACKOFF (same provider) |
| 429 + Retry-After > 10s | SWITCH_NOW (mark OPEN with cooldown) |
| 429 no Retry-After | SWITCH_NOW (OPEN, 60s cooldown) |
| 5xx (500/502/503) | SWITCH_NOW (DEGRADED, 30s cooldown) |
| timeout / network error | RETRY_BACKOFF once, then SWITCH_NOW |
| 400 | FATAL — no retry, surface error |
| 401 / 402 / 403 | DISABLE_PROVIDER (until manual reset) |
| 404 (model not found) | SWITCH_NOW (skip model) |

### Circuit Breaker Thresholds

- `DEGRADED → OPEN` after **3 consecutive failures** (60s cooldown)
- `OPEN → HEALTHY` after cooldown expired AND next call succeeds
- `DISABLED` stays until manual reset (or daily quota reset for quota-OPEN)
- Backoff: `1.5^attempt` seconds, cap 8s, +jitter ±20%

### Persistence

`router/persistence.py` saves state to JSON (atomic tmp+replace):

    {
      "schema_version": 1,
      "saved_at": "2026-12-20T...",
      "states": {
        "groq": {"status": "HEALTHY", "failure_count": 0, "quota_hits_today": 0, ...}
      }
    }

Loaded on router init (`state_path` param). Corrupt file → graceful empty state (no crash).

## Pipeline Modules

### Story Analyzer v3.2 (`scripts/harp_v3/`)

Heuristic candidate detection from SRT (no AI at this stage):

    SRT → parse_srt() → segments
        → analyze_segments() → candidates (HOOK/ATTENTION/REVEAL/PAYOFF/CTA)
        → build_story_sequences() → sequences (HOOK → ATTENTION → REVEAL → PAYOFF chain)

**Scoring:**
- `phrase` match: 30-35 pts per phrase (category-dependent)
- `keyword` match: 10-15 pts per keyword
- `MIN_SCORE = 20` — candidate qualifies if ≥20
- Merge close segments (gap ≤4s, max duration 30s)

**HARP_RULES** — 5 categories, hybrid phrases (v3.1 specific + v3.0 generic):
- HOOK, ATTENTION, REVEAL, PAYOFF, CTA
- Each has phrases (exact substring match) + keywords (word-boundary match)

### AI Verifier (`scripts/pipeline/ai_verifier.py`)

Batch verify candidates via router (1 call for all candidates):

    candidates → build_prompt() → router.route_call() → parse_response()
             → verified_candidates (confidence ≥ 7) + rejected_candidates

**Fallback chain:**
- Router error → `ai_verified=False`, all candidates kept (heuristic-only)
- Parse error → same fallback with `fallback_reason`
- Empty response → same

### Cloud Renderer (`scripts/pipeline/renderer.py`)

ffmpeg clip cutting:

    candidates → select_clips() → top N by rule_score (max 5), dedupe by 45s gap
             → render_all() → per clip: ffmpeg -ss/-t/-vf crop 720x1280 → H.264 + AAC

**Output naming:** `{CATEGORY}_{index:02d}_{start}s.mp4` (e.g. `PAYOFF_01_26s.mp4`)

### Pipeline Orchestrator (`scripts/pipeline/full_pipeline.py`)

    run_pipeline(video, srt, output_dir, router, job_id, max_clips, min_confidence)
      ├── validate_inputs() → parse_srt() → analyze_segments() → build_sequences()
      ├── write story_candidates.json
      ├── verify_candidates() (if router) → write verified_candidates.json
      ├── render_all() → clips/*.mp4
      └── write pipeline_report.json (status, counts, timing, errors)

**Status branches:**
- `completed` — happy path
- `completed_partial` — some clips failed
- `completed_no_candidates` — heuristic found nothing
- `completed_no_verified_candidates` — AI rejected all
- `failed` — input/parse/analyze error
- `failed_render` — all clips failed to render

## Termux CLI (`scripts/autoclip_cli.py`)

    autoclip submit <video> [--job-id ID] [--language id]
      ├── rclone upload → Drive INPUT
      ├── GitHub API workflow_dispatch
      └── record job (~/.autoclip_jobs.json)

    autoclip status [job_id]
      ├── local job record
      └── recent GitHub runs (5)

    autoclip fetch <job_id> [--output dir]
      └── rclone download Drive OUTPUT/{job_id}/PIPELINE → local

    autoclip list
      └── local jobs view

**Config (env from .env):**
- `GITHUB_TOKEN` (required) — PAT with `workflow` scope
- `GITHUB_REPO` — default `zianrm36-netizen/autoclip-infinity`
- `DRIVE_REMOTE` — default `gdrive:AUTOCLIP_INFINITY`

## Configuration Summary

| Env Var | Scope | Default | Purpose |
|---|---|---|---|
| `GROQ_API_KEY` | Local + Cloud | — | Groq primary AI |
| `GEMINI_API_KEY` | Local + Cloud | — | Gemini fallback 1 |
| `OPENROUTER_API_KEY` | Local + Cloud | — | OpenRouter fallback 2 |
| `GITHUB_TOKEN` | Local CLI | — | Trigger workflows |
| `GITHUB_REPO` | Local CLI | `zianrm36-netizen/autoclip-infinity` | Repo target |
| `DRIVE_REMOTE` | Local CLI | `gdrive:AUTOCLIP_INFINITY` | Drive remote |
| `AI_ROUTER_ORDER` | Router | `groq,gemini,openrouter` | Provider chain |
| `AI_ROUTER_MAX_RETRIES` | Router | `1` | Retries per provider |
| `AI_ROUTER_TIMEOUT_S` | Router | `20` | HTTP timeout |
| `AI_ROUTER_LOG_JSON` | Router | `1` | Force JSON logs |
| `AI_ROUTER_LOG_FILE` | Router | None | Optional JSONL log path |

Cloud secrets (GitHub Actions): `RCLONE_CONFIG_CONTENT`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`
