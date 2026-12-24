# AUTOCLIP INFINITY

Automated video clipping pipeline — cloud-operated, free-AI only. Termux is optional remote-terminal tooling, not a video-processing runtime.

**Release baseline:** v1.0.0 (historical release baseline; current integration status is recorded below).
**Current staging status (2026-12-25):** PRs [#34](https://github.com/zianrm36-netizen/autoclip-infinity/pull/34), [#43](https://github.com/zianrm36-netizen/autoclip-infinity/pull/43), [#64](https://github.com/zianrm36-netizen/autoclip-infinity/pull/64), [#66](https://github.com/zianrm36-netizen/autoclip-infinity/pull/66), and [#67](https://github.com/zianrm36-netizen/autoclip-infinity/pull/67) are merged into `cloud-agent-integration-staging`. PR #64 makes staging Bridge deployment manual-only and branch-guarded. PR #66 adds the safe Termux-to-existing-Codespace bootstrap; PR #67 adds the one-link setup guide. **Production readiness is not claimed.**
**Current staging status addendum:** [docs/STAGING_STATUS_2026-12-25.md](docs/STAGING_STATUS_2026-12-25.md).
**Latest verified checks on this exact SHA:** Cloud Runner #188, Bridge Tests #570, Pipeline Tests #515, and Workflow Quality/Security Audit #651 all passed. Staging Worker deployment, D1 migration, Cloudflare Access routing, and health verification remain unverified; the last recorded deployment attempt stopped before D1 access because `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, and `CF_ACCESS_ALLOWED_EMAILS` were missing.
**Current state and validation log:** [PROJECT_STATE.md](PROJECT_STATE.md)
**Full plan:** [MASTER_PLAN.md](MASTER_PLAN.md)
**Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)
**Runbook:** [RUNBOOK.md](RUNBOOK.md)
**One-link Termux guide:** [docs/TERMUX_ONE_LINK_GUIDE.md](docs/TERMUX_ONE_LINK_GUIDE.md)

Historical test counts and earlier staging-only CI results are not proof of readiness. Use the latest checks on the current staging branch and its associated pull requests as the integration gate. CodeRabbit review is skipped for this non-default base branch, so independent automated review remains unavailable.

## What It Does

Upload a source video to Google Drive `INPUT`, then start the cloud workflow from GitHub Actions (or use the optional CLI from any supported computer). GitHub Actions runs the full pipeline and stores approved results in Google Drive.

Pipeline stages (all in cloud):
1. **Whisper Large-v3-Turbo** — extract audio + transcribe → transcript.srt
2. **Story Analyzer v3.3 + Quality Gate** — heuristic candidate detection (HOOK/ATTENTION/REVEAL/PAYOFF/CTA)
3. **AI Verifier** — batch verify candidates via free AI providers with failover (Groq → Gemini → OpenRouter)
4. **Renderer** — ffmpeg clip cuts (720x1280 vertical, H.264 + AAC)
5. **Output** — uploads to Drive `OUTPUT/{job_id}/PIPELINE/`

## Quick Start (Cloud — no Termux required)

1. Upload the source video to Google Drive: `AUTOCLIP_INFINITY/INPUT/`.
2. Open the repository on GitHub and select **Actions → AUTOCLIP INFINITY FULL PIPELINE**.
3. Choose **Run workflow**, enter the exact source filename and a unique job ID.
4. Explicitly enable `confirm_processing` to approve downloading and processing the real video.
5. Enable `confirm_drive_upload` only if you also approve writing the generated output to `AUTOCLIP_INFINITY/OUTPUT/{job_id}/`.
6. Start the workflow and follow its run logs. Results are also preserved as a GitHub Actions artifact.

The separate approvals are intentional: processing and writing to Drive are distinct actions. The workflow checks that the source exists, refuses an existing output job directory, and checks available Drive space before upload.

### Optional Termux remote terminal

See the [one-link Termux guide](docs/TERMUX_ONE_LINK_GUIDE.md). The pinned installer installs/checks GitHub CLI, OpenSSH, and Git, then creates an `autoclip` command that SSH-connects to an existing Codespace. It does not create or start Codespaces, install local Python/FFmpeg/rclone, process videos, run background sync, or deploy Cloudflare resources. The GitHub account on the phone must have access to this repository and authorize the `codespace` scope. Codespaces usage may consume GitHub quota.

### Optional local CLI (not required)

`scripts/autoclip_cli.py` remains available for users who prefer a command-line controller on a supported computer. It is optional; the cloud workflow can be started directly from GitHub Actions without installing Termux or running commands on an Android phone. Its tests remain in CI.

## Prerequisites

**Cloud (GitHub Actions):**
- Repository secrets: `RCLONE_CONFIG_CONTENT` for Google Drive access.
- `GROQ_API_KEY`, `GEMINI_API_KEY`, and `OPENROUTER_API_KEY` are optional AI verification providers; the pipeline can fall back to heuristic-only mode if unavailable.
- Access to the repository's Actions tab and permission to run the workflow.

**Source storage:**
- The selected source video must already exist in `AUTOCLIP_INFINITY/INPUT/` on the configured Google Drive remote.
- No Termux installation, Android shell, local Python environment, or phone-side background process is required for the cloud workflow.

## Architecture

    +----------------------+     +----------------------+     +-----------------------+
    |  GitHub Actions UI   | --> |  Google Drive        | --> |  GitHub Actions       |
    |  Manual cloud trigger|     |  AUTOCLIP_INFINITY/  |     |  (cloud processing)   |
    |  no phone agent      |     |  INPUT / OUTPUT      |     |  Whisper + HARP +     |
    +----------------------+     +----------------------+     |  AI verify + ffmpeg   |
                                                               +-----------------------+
                                                                          |
                                                                          v
                                                               +-----------------------+
                                                               |  Approved output      |
                                                               |  Drive OUTPUT +       |
                                                               |  Actions artifact     |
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
    |   |-- autoclip_cli.py      Optional local CLI (not needed for cloud operation)
    |   |-- termux/install.sh    Optional phone bootstrap for remote Codespaces SSH
    |   |-- router_smoke.py      3-provider live smoke test
    |   |-- router_live_failover_test.py  Live failover verification
    |   |-- autoclip_sync.sh     Optional local rclone sync helper (not required)
    |   |-- harp_v3/             Story Analyzer v3.2 + tests + fixtures
    |   `-- pipeline/            Cloud pipeline modules (renderer, ai_verifier, full_pipeline)
    |-- legacy/engine/           Archived legacy ENGINE scripts (8 files + README)
    |-- docs/                    PROVIDER_INVENTORY.md, FAILOVER_DESIGN.md, TERMUX_ONE_LINK_GUIDE.md, STAGING_STATUS_2026-12-25.md
    |-- MASTER_PLAN.md           M1-M8 roadmap
    |-- PROJECT_STATE.md         Current milestone + audit findings + closure summaries
    |-- ARCHITECTURE.md          Detailed architecture doc
    |-- RUNBOOK.md               Operations guide
    |-- requirements.txt         Optional local CLI deps (requests)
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
| Optional local CLI | scripts/autoclip_cli.py | AVAILABLE (not required for cloud operation) |
| Termux bootstrap | scripts/termux/install.sh | MERGED TO STAGING (optional remote terminal only) |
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
2. All heavy processing and normal operation = cloud. A local CLI is optional, never required.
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
- M6  Cloud Orchestration & Optional Local CLI — CLOSED
- M7  End-to-End Testing — CLOSED (169 tests, real AI verified)
- M8  Production Hardening & Handoff — CURRENT (docs + release)

## Known Gaps / Backlog (post-v1.0)

- YouTube/TikTok URL support (yt-dlp) — deferred to v1.1
- Cloud workflow real execution — needs GitHub Secrets (`RCLONE_CONFIG_CONTENT`; optional AI provider keys); run directly from GitHub Actions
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
