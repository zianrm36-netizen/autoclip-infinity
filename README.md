# AUTOCLIP INFINITY

Cloud-first automated video clipping pipeline.

**Compute mode:** cloud-first; video processing stays in cloud. An optional Termux AI Terminal client is under development as a lightweight control surface (not deployed yet).
**Compute:** GitHub Actions (Ubuntu runners)
**Storage:** dedicated Google Drive folder `AUTOCLIP_INFINITY/{INPUT,OUTPUT}`
**Main workflow:** `.github/workflows/cloud-full-pipeline.yml`
**Visual candidate workflow:** `.github/workflows/cloud-clip-engine.yml`


## AI Terminal (Termux Preview)

A new isolated terminal client and Cloudflare Worker backend are being developed on a draft feature branch. The intended entry point is the single command `autoclip`, followed by AUTOCLIP ID/password login. The client uses Python's standard library only and can be reinstalled on another phone; it stores a revocable session token, not the password.

Current prototype scope is chat plus read-only Bridge status/job lookup. Task submission, video processing, repository writes, and deployment commands are intentionally disabled. The Worker, D1 database, Workers AI binding, and Bridge connection have **not** been deployed or configured. Do not run the installer from the main branch until the feature is merged and a verified server URL is published. See [terminal/README.md](terminal/README.md).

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
| Bridge execution CLI | scripts/autoclip_cli.py | REQUIRED by Bridge Agent | Cloud job dispatch/status helper; not the new Termux chat client |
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
2. All compute and processing run in the cloud; Termux may be used only as an optional control client, never for video processing.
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

## Current Readiness — 2026-12-24

**Important:** the project is not yet a one-tap, end-to-end production app. The verified operating path is still manual GitHub Actions dispatch. The Android chat/PWA, remote MCP connection, and automatic job submission are proposals or staging work, not deployed features.

- The main cloud pipeline is present in the repository and has unit-test coverage, but the current full Whisper → HARP → render → Drive workflow has not been verified end-to-end with a real source video in this readiness checkpoint.
- The latest PR #54 head passed the Full Test Suite, HARP Unit Tests, and Cloud Workflow Lint on GitHub Actions. PR #55 Bridge tests also passed on its own branch. These are synthetic/CI checks, not proof of a live deployment.
- The Cloudflare PWA/Workers AI design is a proposal only. Workers AI free allowance is finite and may be exhausted; the application must stop clearly at quota exhaustion and must never upgrade or fall back to paid services.
- Optional Groq, Gemini, and OpenRouter credentials are not bundled. Their free-tier availability, model access, rate limits, and signup requirements can change. No paid key or billing fallback is permitted.
- GitHub Actions, Google Drive, and Cloudflare are external services with their own terms and changing free limits. 'Free' means no paid plan or billing is intentionally configured; it does not mean unlimited capacity or guaranteed availability.
- Do not run real-media processing, change Drive data, configure OAuth/secrets, alter Cloudflare Access, expose endpoints, merge PRs, or deploy without the required explicit approval.

### Next release gates

1. Resolve and explain the separate Workflow Quality/Security run anomaly; do not treat missing job details as a pass.
2. Reconcile the staging PR dependencies and run all relevant tests against the final combined branch head.
3. Build and test the installable PWA + Worker + read-only MCP prototype using synthetic data only.
4. Verify no paid provider, paid hosting, card requirement, automatic billing, or paid fallback exists in the chosen configuration.
5. Obtain approval for account authentication/secrets and then verify read-only scoped Drive connectivity.
6. Obtain separate approval for one controlled real-video end-to-end test; preserve INPUT and existing OUTPUT.
7. Only after all gates pass, prepare a release candidate and request merge/deployment approval.

