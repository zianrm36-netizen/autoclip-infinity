# AUTOCLIP INFINITY

Automated video clipping pipeline — cloud-first, Termux-controlled, free-AI only.

**Release baseline:** v1.0.0 (historical release baseline; see current integration status below)
**Current integration status (2026-12-23):** staging-only; **NOT production-ready**. Bridge/Cloud Runner integration remains in Draft PR #18 and has not been merged or deployed.
**Current staging branch:** `cloud-agent-integration-staging`
**Latest verified staging code:** `cb5dabe4514c7c3a564b2b973e5fd39ee4b4ae09` (Cloud Runner, Pipeline, Bridge, Actionlint, and Zizmor checks passed)
**Pull request:** [#18 — Draft / Open / Not merged](https://github.com/zianrm36-netizen/autoclip-infinity/pull/18)
**Current state and validation log:** [PROJECT_STATE.md](PROJECT_STATE.md)
**Full plan:** [MASTER_PLAN.md](MASTER_PLAN.md)
**Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)
**Runbook:** [RUNBOOK.md](RUNBOOK.md)

The original v1.0 pipeline test count is historical. Current staging PR checks passed on head `704a79aae65d7f26726c38e9cdb8e547d56093d4`: Pipeline Tests and Bridge Tests. Workflow Quality & Security (Actionlint + Zizmor) also passed on functional workflow change `df9741612ffefd7be7b18b8a791f07b487660f57`. CodeRabbit review is skipped for this non-default base branch, so independent automated review remains unavailable.

## What It Does

Send a video via Termux CLI → cloud GitHub Actions runs the full pipeline → clips land in Google Drive.

Pipeline stages (all in cloud):
1. **Whisper Large-v3-Turbo** — extract audio + transcribe → transcript.srt
2. **Story Analyzer v3.2** — heuristic candidate detection (HOOK/ATTENTION/REVEAL/PAYOFF/CTA)
3. **AI Verifier** — batch verify candidates via free AI providers with failover (Groq → Gemini → OpenRouter)
4. **Renderer** — ffmpeg clip cuts (720x1280 vertical, H.264 + AAC)
5. **Output** — uploads to Drive `OUTPUT/{job_id}/PIPELINE/`

## Quick Start (Termux)

    # 1. Submit a video (upload + trigger cloud workflow)
    python3 scripts/autoclip_cli.py submit ~/storage/shared/AUTOCLIP/INPUT/video.mov --confirm-source-upload --confirm-processing --confirm-drive-upload

    # 2. Check status (local record + recent GitHub runs)
    python3 scripts/autoclip_cli.py status

    # 3. Fetch results when done
    python3 scripts/autoclip_cli.py fetch <job_id>

    # 4. List all local jobs
    python3 scripts/autoclip_cli.py list

## Prerequisites

**Termux (local):**
- Python 3.11+, git, rclone, ffmpeg
- `.env` with API keys:
  - `GROQ_API_KEY` (required for AI verify)
  - `GEMINI_API_KEY` (optional, failover)
  - `OPENROUTER_API_KEY` (optional, failover)
  - `GITHUB_TOKEN` (required — GitHub PAT with `workflow` scope for CLI trigger)
- rclone configured for Drive (`gdrive:` remote)

**Cloud (GitHub Actions):**
- Repo secrets: `RCLONE_CONFIG_CONTENT` (existing) + `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` (AI verify — workflow falls back to heuristic-only if missing)

## Architecture

    +------------------+     +----------------------+     +-----------------------+
    |  Termux (local)  | --> |  Google Drive        | --> |  GitHub Actions       |
    |  CLI + control   |     |  AUTOCLIP_INFINITY/  |     |  (cloud heavy)        |
    |  no heavy proc.  |     |  INPUT / OUTPUT      |     |  Whisper + ffmpeg     |
    +------------------+     +----------------------+     +-----------------------+
                                                                  |
                                                                  v
                                                          +-----------------------+
                                                          |  AI Router (failover) |
                                                          |  Groq -> Gemini ->    |
                                                          |  OpenRouter           |
                                                          +-----------------------+

## Directory Structure

    autoclip-infinity/
    |-- .github/workflows/        Cloud, CI, and staging automation (14 workflows)
    |   |-- cloud-full-pipeline.yml       MAIN: Whisper -> analyze -> verify -> render
    |   |-- cloud-router-health.yml       AI provider health check
    |   |-- cloud-drive-test.yml          Drive connectivity test
    |   |-- cloud-agent-runner.yml         Staging queue runner (manual opt-in)
    |   |-- ffmpeg-test.yml               FFmpeg sanity
    |   |-- pipeline-tests.yml            Core pipeline and CLI tests
    |   |-- bridge-tests.yml              Bridge/recovery tests
    |   |-- cloud-agent-runner.yml         Staging queue runner (manual opt-in)
    |   `-- workflow-quality-security.yml  Actionlint + Zizmor audit
    |-- router/                  AI Router package (failover, circuit breaker)
    |   |-- core.py              AIClipRouter + route_call + backoff
    |   |-- state.py             ProviderState (HEALTHY/DEGRADED/OPEN/DISABLED)
    |   |-- persistence.py       State save/load JSON
    |   |-- config.py            Env config (AI_ROUTER_ORDER, max_retries, etc)
    |   |-- errors.py            RouterFatal, AllProvidersExhausted
    |   |-- logging_json.py      JSON structured logging
    |   |-- adapters/            Groq, Gemini, OpenRouter + MockAdapter + registry
    |   `-- tests/               43 tests
    |-- scripts/
    |   |-- autoclip_cli.py      Termux CLI (submit/status/fetch/list)
    |   |-- router_smoke.py      3-provider live smoke test
    |   |-- router_live_failover_test.py  Live failover verification
    |   |-- autoclip_sync.sh     rclone INPUT/OUTPUT sync
    |   |-- harp_v3/             Story Analyzer v3.2 + tests + fixtures
    |   `-- pipeline/            Cloud pipeline modules (renderer, ai_verifier, full_pipeline)
    |-- legacy/engine/           Archived legacy ENGINE scripts (8 files + README)
    |-- docs/                    PROVIDER_INVENTORY.md, FAILOVER_DESIGN.md
    |-- MASTER_PLAN.md           M1-M8 roadmap
    |-- PROJECT_STATE.md         Current milestone + audit findings + closure summaries
    |-- ARCHITECTURE.md          Detailed architecture doc
    |-- RUNBOOK.md               Operations guide
    |-- requirements.txt         Termux deps (requests)
    |-- requirements-cloud.txt   Cloud deps (faster-whisper, av, requests)
    `-- .env.example             API key template (actual .env gitignored)

The former `cloud-job.yml` placeholder, frozen duplicate `cloud-transcription.yml`, legacy `cloud-clip-engine.yml`, endpoint-only `cloud-test.yml`/`provider_scanner.py`, and no-op `trigger-smoke.yml` were removed after checking that the supported pipeline, tests, and queue runner do not depend on them. The supported CLI submits to `cloud-full-pipeline.yml`; the Bridge queue worker is isolated in `cloud-agent-runner.yml`.

## Component Status

| Component | Location | Status |
|---|---|---|
| Whisper Large-v3-Turbo | .github/workflows/cloud-full-pipeline.yml | WORKING (integrated) |
| Story Analyzer v3.2 (HARP) | scripts/harp_v3/story_analyzer.py | WORKING (26 tests) |
| AI Router (failover) | router/ | WORKING (43 tests) |
| Cloud renderer (ffmpeg) | scripts/pipeline/renderer.py | WORKING (20 tests) |
| AI verifier (batch) | scripts/pipeline/ai_verifier.py | WORKING (28 tests) |
| Pipeline orchestrator | scripts/pipeline/full_pipeline.py | WORKING (17 tests) |
| Unified workflow | .github/workflows/cloud-full-pipeline.yml | WORKING (11 steps) |
| Termux CLI | scripts/autoclip_cli.py | WORKING (35 tests) |
| Legacy ENGINE | legacy/engine/ | ARCHIVED (deleted from local, kept in repo) |

## Testing

169 tests across 4 suites (all pass):

    # Router (failover, circuit breaker, persistence, logging)
    python3 -m unittest discover -s router/tests -t . -b         # 43 tests

    # Story Analyzer v3.2 (parse, scoring, sequences, fixtures)
    python3 -m unittest discover -s scripts/harp_v3 -t . -b       # 26 tests

    # Pipeline (renderer, ai_verifier, full_pipeline)
    python3 -m unittest discover -s scripts/pipeline -t . -b      # 65 tests

    # CLI (env, jobs store, GitHub API, rclone, commands)
    python3 -m unittest -b scripts/test_autoclip_cli.py           # 35 tests

Live smoke tests (require `.env` keys):

    python3 scripts/router_smoke.py                  # 3 providers live check
    python3 scripts/router_live_failover_test.py     # 4 failover scenarios

## Rules (non-negotiable)

1. No rebuild of working components (Whisper cloud, HARP visual)
2. Heavy processing = cloud. Termux = control only.
3. Free AI providers only — no paid API
4. One terminal command at a time — wait, analyze, then next
5. No delete / commit / secret changes without explicit approval
6. Update PROJECT_STATE.md after each important step
7. AI Router must auto-failover on quota / rate limit / provider error

## Roadmap

M1 -> M2 -> M3 -> M4 -> M5 -> M6 -> M7 -> M8 (all CLOSED by v1.0)
Full detail: [MASTER_PLAN.md](MASTER_PLAN.md)

- M1  Audit & Foundation — CLOSED
- M2  AI Router — Design & Skeleton — CLOSED
- M3  AI Router — Failover & Observability — CLOSED
- M4  Story Analyzer v3.2 Stabilization — CLOSED
- M5  Full Cloud Migration — CLOSED (legacy deleted)
- M6  Cloud Orchestration & Termux CLI — CLOSED
- M7  End-to-End Testing — CLOSED (169 tests, real AI verified)
- M8  Production Hardening & Handoff — CURRENT (docs + release)

## Known Gaps / Backlog (post-v1.0)

- YouTube/TikTok URL support (yt-dlp) — deferred to v1.1
- Cloud workflow real execution — needs GitHub Secrets (GROQ/GEMINI/OPENROUTER_API_KEY) + GITHUB_TOKEN for CLI
- Subtitle burn-in — currently clips are raw ffmpeg cut (no burned-in subtitle). Legacy renderer had it, removed for v1.0 simplicity
- Visual scene detector (scripts/harp/analyzer.py) — present in repo but not wired to pipeline (text-based v3.2 sufficient for v1.0)
- Monitoring & alerting — GitHub Actions notifications / log aggregation deferred to v1.1
- Multi-language Story Analyzer rules — currently Indonesian-focused

## License

Personal project — see repo owner. No external license declared.

## Credits

- Whisper: faster-whisper (large-v3-turbo, int8 CPU)
- AI providers: Groq, Google Gemini, OpenRouter (free tiers)
- ffmpeg, rclone, GitHub Actions
