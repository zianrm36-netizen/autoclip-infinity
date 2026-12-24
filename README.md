# AUTOCLIP INFINITY

Cloud-first automated video clipping pipeline.

**Current operating mode:** cloud-only. No Termux, Android scripts, or local device setup is required.
**Compute:** GitHub Actions (Ubuntu runners)
**Storage:** dedicated Google Drive folder `AUTOCLIP_INFINITY/{INPUT,OUTPUT}`
**Main workflow:** `.github/workflows/cloud-full-pipeline.yml`
**Visual candidate workflow:** `.github/workflows/cloud-clip-engine.yml`

## What It Does

Place a source video in the dedicated Google Drive `INPUT/` folder, then start the full pipeline from GitHub Actions. The cloud workflow downloads the selected file, transcribes it with Whisper Large-v3-Turbo, analyzes the transcript with Story Analyzer/HARP v3.2, optionally verifies candidates through the free-provider AI Router, renders vertical clips, and writes reports and clips to `OUTPUT/{job_id}/PIPELINE/`.

The separate cloud clip engine uses HARP v2 visual signals (scene changes and active audio) for preliminary candidate ranking. It is not a replacement for the transcript-aware full pipeline and does not yet perform semantic Reveal/Payoff analysis.

## Quick Start (Cloud Only)

1. Upload one supported video file (`.mp4`, `.mov`, `.mkv`, `.webm`, or `.m4v`) into `AUTOCLIP_INFINITY/INPUT/`.
2. Open the repository's **Actions** tab and select **AUTOCLIP INFINITY FULL PIPELINE**.
3. Choose **Run workflow**, enter the exact filename, a unique job ID, and the Whisper language code (default `id`).
4. Wait for the workflow to finish. Results are written to `AUTOCLIP_INFINITY/OUTPUT/{job_id}/PIPELINE/` and attached as a short-lived GitHub Actions artifact.

The workflow checks Drive access, quota, INPUT availability, and whether the OUTPUT job ID already exists before processing. It requires at least 1 GiB of free Drive space and refuses to overwrite an existing job folder.

## Prerequisites

**GitHub repository secrets:**
- `RCLONE_CLIENT_ID`
- `RCLONE_CLIENT_SECRET`
- `RCLONE_REFRESH_TOKEN`
- `GROQ_API_KEY` (optional)
- `GEMINI_API_KEY` (optional)
- `OPENROUTER_API_KEY` (optional)

The three rclone OAuth secrets are used to access only the dedicated `AUTOCLIP_INFINITY` Drive root configured in the workflows. AI keys are optional; without them, the pipeline falls back to heuristic-only candidate selection.

## Architecture

```text
Google Drive INPUT
       |
       v
GitHub Actions cloud workflow
       |
       +--> Whisper transcription
       +--> Story Analyzer / HARP v3.2
       +--> Optional AI Router verification (free providers)
       +--> FFmpeg vertical clip rendering
       |
       v
Google Drive OUTPUT/{job_id}/PIPELINE
```

No local phone compute or Termux process is part of the operating path.

## Directory Structure

    autoclip-infinity/
    |-- .github/workflows/        Cloud workflows (8 total, workflow_dispatch only)
    |   |-- cloud-full-pipeline.yml       MAIN: Whisper -> analyze -> verify -> render
    |   |-- cloud-transcription.yml       Whisper-only (frozen)
    |   |-- cloud-router-health.yml       AI provider health check
    |   |-- cloud-clip-engine.yml         Test clip engine (3x30s)
    |   |-- cloud-drive-test.yml          Drive connectivity test
    |   |-- cloud-job.yml                 Generic worker
    |   |-- cloud-test.yml                Sanity + provider scanner
    |   `-- ffmpeg-test.yml               FFmpeg sanity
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
    |   |-- autoclip_cli.py      Legacy local CLI (not required for cloud-only operation)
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
    |-- requirements.txt         Legacy local utility dependency (requests)
    |-- requirements-cloud.txt   Cloud deps (faster-whisper, av, requests)
    `-- .env.example             API key template (actual .env gitignored)

## Component Status

| Component | Location | Status |
|---|---|---|
| Whisper Large-v3-Turbo | .github/workflows/cloud-transcription.yml | WORKING (frozen) |
| Story Analyzer v3.2 (HARP) | scripts/harp_v3/story_analyzer.py | WORKING (26 tests) |
| AI Router (failover) | router/ | WORKING (43 tests) |
| Cloud renderer (ffmpeg) | scripts/pipeline/renderer.py | WORKING (20 tests) |
| AI verifier (batch) | scripts/pipeline/ai_verifier.py | WORKING (28 tests) |
| Pipeline orchestrator | scripts/pipeline/full_pipeline.py | WORKING (17 tests) |
| Unified workflow | .github/workflows/cloud-full-pipeline.yml | WORKING (11 steps) |
| Legacy local CLI | scripts/autoclip_cli.py | NOT REQUIRED | Historical utility |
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

1. No rebuild of working components (Whisper cloud, HARP visual, cloud-clip-engine)
2. All compute and control run in the cloud; no Termux dependency.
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
- M6  Cloud Orchestration & Remote Control — CLOSED
- M7  End-to-End Testing — CLOSED (169 tests, real AI verified)
- M8  Production Hardening & Handoff — CURRENT (docs + release)

## Known Gaps / Backlog (post-v1.0)

- YouTube/TikTok URL support (yt-dlp) — deferred to v1.1
- Cloud workflow real execution — needs GitHub Secrets (GROQ/GEMINI/OPENROUTER_API_KEY) + GITHUB_TOKEN for CLI
- Subtitle burn-in — implemented in the cloud renderer; synthetic FFmpeg render + ffprobe integration test passes. Real-source timing/appearance still awaits controlled E2E validation.
- Visual scene detector (scripts/harp/analyzer.py) — present in repo but not wired to pipeline (text-based v3.2 sufficient for v1.0)
- Monitoring & alerting — GitHub Actions notifications / log aggregation deferred to v1.1
- Multi-language Story Analyzer rules — currently Indonesian-focused

## License

Personal project — see repo owner. No external license declared.

## Credits

- Whisper: faster-whisper (large-v3-turbo, int8 CPU)
- AI providers: Groq, Google Gemini, OpenRouter (free tiers)
- ffmpeg, rclone, GitHub Actions

## Current Readiness — 2026-12-24

**Status:** the cloud MVP has passed automated CI and the critical staging Cloud Runner integration has been merged into the recovery staging branch. It is not yet a verified real-video production service.

- Main now includes synchronized subtitle burn-in (PR #58) and a fail-closed publication gate that blocks failed, partial, or empty outputs (PR #56).
- Main Full Test Suite, HARP Unit Tests, and actionlint all passed after those merges. The renderer also passed a synthetic FFmpeg render checked by ffprobe.
- Cloud Runner staging integration (PR #18) passed Pipeline Tests, Cloud Runner validation, Bridge Tests, workflow syntax checks, and workflow security audit before merging into `recovery-engine-staging`.
- Staging Drive configuration now builds from the existing `RCLONE_CLIENT_ID`, `RCLONE_CLIENT_SECRET`, and `RCLONE_REFRESH_TOKEN` secrets, validates the immutable AUTOCLIP_INFINITY root, and uses `gdrive:INPUT` / `gdrive:OUTPUT`. No secrets were changed.
- The legacy ADV150 workflow no longer runs on branch pushes. Real processing and Drive upload require a manual dispatch with two explicit confirmations, both defaulting to false.
- No real video was processed during these changes and no Drive INPUT/OUTPUT was written. The latest staging release run passed all tests and security checks, then stopped before D1 access because `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, and `CF_ACCESS_ALLOWED_EMAILS` are missing. No D1 or Worker was created or deployed.
- The dashboard/PWA and remote MCP control surface remain staging/design work, not a deployed Personal Workplace.
- Free provider quotas are finite; no paid API fallback or automatic billing is permitted.

### Remaining release gates

1. Deploy the isolated Bridge staging Worker from the approved staging branch after its exact-commit CI is green.
2. Run one controlled real-video E2E only after confirming the source video, job ID, and Drive OUTPUT write approval.
3. Inspect the resulting clips, subtitle synchronization, HARP selection, reports, manifest, and remote checksums.
4. Fix any defects found in that real E2E and repeat until the complete path passes without overwriting existing Drive data.
5. Complete the Personal Workplace dashboard/read-only API/MCP integration after the core MVP is proven.
6. Only then prepare and approve a production release.

The main code changes are merged, but **production readiness is not claimed** until the real-video E2E and deployment gates pass.
