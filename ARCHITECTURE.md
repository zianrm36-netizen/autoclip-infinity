# AUTOCLIP INFINITY — Architecture

**Version:** v1.0
**Last Updated:** 2026-12-20
**Related:** [README.md](README.md), [RUNBOOK.md](RUNBOOK.md), [MASTER_PLAN.md](MASTER_PLAN.md)

## System Overview

Cloud-operated architecture (no Android/Termux runtime dependency):

    ┌─────────────────┐   ┌──────────────┐   ┌─────────────────┐
    │  CONTROL        │   │  STORAGE     │   │  COMPUTE        │
    │  GitHub Actions │──▶│  Google Drive│──▶│  GitHub Actions │
    │  workflow UI    │   │  INPUT/OUTPUT│   │  Ubuntu runner  │
    └─────────────────┘   └──────────────┘   └─────────────────┘
                                                  │
                                                  ▼
                                           ┌─────────────────┐
                                           │  AI Layer       │
                                           │  Free providers │
                                           │  + failover     │
                                           └─────────────────┘

**Design principles:**
1. **Cloud operation = default** — trigger and monitor the supported workflow from GitHub Actions; no Termux or Android background process is required
2. **Cloud = all compute** — GitHub Actions runner executes all ffmpeg/python work
3. **Drive = storage bridge** — INPUT (source videos) and OUTPUT (results) in `gdrive:AUTOCLIP_INFINITY/`
4. **Free AI only** — 3 providers (Groq, Gemini, OpenRouter) with automatic failover
5. **Graceful degradation** — every AI call has a heuristic fallback

## End-to-End Data Flow

    [User opens GitHub Actions]
           │
           ├─ 1. Upload source video to Drive INPUT (using Drive/web app)
           │
           ├─ 2. Run AUTOCLIP INFINITY FULL PIPELINE
           │     ├── Explicitly approve processing
           │     ├── Optionally approve Drive output upload
           │     ├── rclone download video ← Drive INPUT
           │     ├── Whisper → transcript.srt
           │     ├── Story Analyzer / HARP → candidates
           │     ├── AI Verifier (via Router) → verified candidates
           │     ├── Renderer (ffmpeg) → clips/*.mp4
           │     └── Save artifact; optionally upload → Drive OUTPUT/{job_id}/PIPELINE/
           │
           └─ 3. Review run logs / download Actions artifact / retrieve Drive output

## Output Structure

    gdrive:AUTOCLIP_INFINITY/OUTPUT/{job_id}/PIPELINE/
    ├── transcript.srt              # Whisper output (subtitle file)
    ├── transcript.txt              # Plain text transcript
    ├── whisper_report.json         # Whisper metadata (language, segments)
    ├── story_candidates.json       # v3.3 quality-gated heuristic candidates
    ├── verified_candidates.json    # AI-verified + rejected + fallback info
    ├── pipeline_report.json        # Orchestrator summary (counts, timing, errors)
    └── clips/                      # Rendered vertical clips (720x1280)
        ├── HOOK_01_12s.mp4
        ├── PAYOFF_02_26s.mp4
        └── ...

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

### Story Analyzer v3.3 (`scripts/harp_v3/`)

Candidates pass a deterministic quality gate before AI verification:
- finite, ordered timestamps bounded by the transcript's source duration;
- maximum candidate duration of 90 seconds;
- finite scores from 0 to 100 and non-empty transcript evidence;
- same-category near-duplicate suppression while preserving cross-category story overlap;
- rejected candidates retained with explicit reason codes.

The same gate is applied when restoring cached HARP analysis; cache checksums alone do not bypass current validation.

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

## Optional local CLI (`scripts/autoclip_cli.py`) — not required

    Optional command-line helpers for supported desktop environments:
      autoclip submit <video> [--job-id ID] [--language id]
      autoclip status [job_id]
      autoclip fetch <job_id> [--output dir]
      autoclip list

    These commands are convenience tooling only. The supported cloud workflow
    can be run directly from GitHub Actions without this CLI or a phone agent.

**Optional local CLI config (only when choosing to use the CLI):**
- `GITHUB_TOKEN` (required) — PAT with `workflow` scope
- `GITHUB_REPO` — default `zianrm36-netizen/autoclip-infinity`
- `DRIVE_REMOTE` — default `gdrive:AUTOCLIP_INFINITY`

## Configuration Summary

| Env Var | Scope | Default | Purpose |
|---|---|---|---|
| `GROQ_API_KEY` | Local + Cloud | — | Groq primary AI |
| `GEMINI_API_KEY` | Local + Cloud | — | Gemini fallback 1 |
| `OPENROUTER_API_KEY` | Local + Cloud | — | OpenRouter fallback 2 |
| `GITHUB_TOKEN` | Optional local CLI | — | Trigger workflows from a computer |
| `GITHUB_REPO` | Optional local CLI | `zianrm36-netizen/autoclip-infinity` | Repo target |
| `DRIVE_REMOTE` | Optional local CLI | `gdrive:AUTOCLIP_INFINITY` | Drive remote |
| `AI_ROUTER_ORDER` | Router | `groq,gemini,openrouter` | Provider chain |
| `AI_ROUTER_MAX_RETRIES` | Router | `1` | Retries per provider |
| `AI_ROUTER_TIMEOUT_S` | Router | `20` | HTTP timeout |
| `AI_ROUTER_LOG_JSON` | Router | `1` | Force JSON logs |
| `AI_ROUTER_LOG_FILE` | Router | None | Optional JSONL log path |

Cloud secrets (GitHub Actions): `RCLONE_CONFIG_CONTENT`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`
