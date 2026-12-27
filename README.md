# AUTOCLIP INFINITY

Automated video clipping pipeline — cloud-operated, free-AI only. Termux is an optional project-control surface through the `workspace` launcher, not a video-processing runtime.

**AI Editorial Engine (merged to staging):** AI-first editorial discovery replaces lexical HARP candidate generation. Visual Intelligence and Campaign Intelligence run before candidate discovery; HARP v4 Hook/Attention/Reveal/Payoff standards are embedded as AI editorial policy, with a standalone moment path when a full story arc is absent. AI Verifier, Editing Director, FFmpeg/FFprobe checks, and post-render Adaptive QC remain. Provider failure fails closed without heuristic candidates. Real-source creative validation remains pending. See [docs/AI_EDITORIAL_ENGINE.md](docs/AI_EDITORIAL_ENGINE.md).

**AI Router providers:** Groq → Gemini → OpenRouter → Z.AI. Z.AI is an optional fourth provider when `ZAI_API_KEY` is configured and is restricted to the approved free Flash model IDs. Its proven responsive default is `glm-4.5-flash`, `glm-4.7-flash` is the bounded text fallback, and `glm-4.6v-flash` is vision-only. Free-tier quotas and provider availability still apply. See [docs/ZAI_STANDARD_API.md](docs/ZAI_STANDARD_API.md).

**Release baseline:** v1.0.0 (historical release baseline; current integration status is recorded below).
**Operating architecture (2026-12-26):** GitHub Actions is the cloud execution engine; Google Drive remains the INPUT/OUTPUT store; Termux is an optional mobile control surface through the `workspace` launcher. Codespaces and Cloudflare are not required or part of the active operating path. Video processing runs only on cloud runners.
**AI Producer Studio:** Phase 2 visual intelligence, Phase 3 evidence-led campaign intelligence, and Phase 4 adaptive HARP-stage editing are implemented in staging through [PR #127](https://github.com/zianrm36-netizen/autoclip-infinity/pull/127) and [PR #128](https://github.com/zianrm36-netizen/autoclip-infinity/pull/128). Phase 4 adds separate Hook/Attention/Reveal/Payoff or moment directions, HARP-derived timed overlays, visual-safe placement, and renderer-owned subtitle presets. Live real-video provider and Android UI validation remain pending. Phase 2 was delivered through [PR #119](https://github.com/zianrm36-netizen/autoclip-infinity/pull/119), [PR #121](https://github.com/zianrm36-netizen/autoclip-infinity/pull/121), and [PR #122](https://github.com/zianrm36-netizen/autoclip-infinity/pull/122).
**Phase 3 design:** [docs/AI_PRODUCER_STUDIO_PHASE_3.md](docs/AI_PRODUCER_STUDIO_PHASE_3.md) documents campaign categories and evidence-led strategy.
**Phase 4 design:** [docs/AI_PRODUCER_STUDIO_PHASE_4.md](docs/AI_PRODUCER_STUDIO_PHASE_4.md) documents adaptive stage direction, timed overlays, subtitle presets, and safety boundaries.
**Phase 5:** Adaptive Quality Control is merged through [PR #129](https://github.com/zianrm36-netizen/autoclip-infinity/pull/129). It adds deterministic FFprobe/FFmpeg integrity checks, bounded two-frame Gemini Vision review per clip, evidence-led AI scoring, and a fail-closed Drive publication gate. PR and post-merge CI passed; live source validation remains pending. See [docs/AI_PRODUCER_STUDIO_PHASE_5.md](docs/AI_PRODUCER_STUDIO_PHASE_5.md).
**Phase 6:** Continuous Learning & Performance Intelligence is merged through [PR #130](https://github.com/zianrm36-netizen/autoclip-infinity/pull/130). It analyzes user-provided metric snapshots by platform and campaign, with minimum sample thresholds and advisory-only outputs. No scraping, posting, ad spend, Drive writes, or HARP overrides. See [docs/AI_PRODUCER_STUDIO_PHASE_6.md](docs/AI_PRODUCER_STUDIO_PHASE_6.md).
**Phase 7:** Performance-aware AI Producer Chat is merged through [PR #131](https://github.com/zianrm36-netizen/autoclip-infinity/pull/131); the one-link Termux installer was refreshed through [PR #132](https://github.com/zianrm36-netizen/autoclip-infinity/pull/132). Send a validated `/performance {JSON}` command from Termux to provide compact, evidence-led metrics context to the existing AI Producer. No platform scraping, HARP override, posting, spend, render, or upload. See [docs/AI_PRODUCER_STUDIO_PHASE_7.md](docs/AI_PRODUCER_STUDIO_PHASE_7.md).
**Phase 8:** Public Trend Intelligence merged through [PR #134](https://github.com/zianrm36-netizen/autoclip-infinity/pull/134), commit `c54371b08f5a9e9440dee2e42c5fd52ba48ffe28`. The explicit `/public-trends` chat command fetches a bounded Google Trends Indonesia public RSS snapshot and adds official TikTok Creative Center links as non-scraped research references. Workspace/AI Studio Tests [#51995341960](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/51995341960) and Pipeline Tests [#51995341968](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/51995341968) passed. Search interest is not video performance; live feed and provider round-trip remain unverified. See [docs/AI_PRODUCER_STUDIO_PHASE_8.md](docs/AI_PRODUCER_STUDIO_PHASE_8.md).
**Phase 9:** Final integration hardening merged through [PR #135](https://github.com/zianrm36-netizen/autoclip-infinity/pull/135), commit `ada69c92ce44ac99d3ef7b8bfa5141267068da15`. Synthetic real FFmpeg rendering, Adaptive QC, and the actual Drive upload eligibility validator are tested as one contract; QC downgrade is blocked. Pipeline Tests [#51995647299](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/51995647299) passed. All nine engineering phases are merged to staging; live feed/provider, Android, real-source QC, and Drive OUTPUT checks remain external. Production readiness is not claimed. See [docs/AI_PRODUCER_STUDIO_RELEASE_1_0.md](docs/AI_PRODUCER_STUDIO_RELEASE_1_0.md).
**Latest AI Studio staging checkpoint:** Engineering Phases 1–9 remain merged. AI Editorial Engine PR #138 and Z.AI default-model PR #150 are also merged. Latest runtime-code checkpoint is `1061b529a940e26ad8faec708d6cc85cd4c947d2`; post-merge AUTOCLIP Pipeline Tests [run #52017409005](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52017409005) passed on that code. Later documentation-only updates do not change this tested runtime code. Live real-source processing, QC, Android UI, and separately approved Drive OUTPUT publication remain external validation gates.
**Drive readiness:** A prior read-only inventory and source-capacity/media-validation runs were recorded, but the current INPUT file identity and availability have not been re-verified in this session. No Drive output write has been tested; end-to-end processing and upload remain unverified.
**Deferred architecture:** the web dashboard and Cloudflare Worker/D1/Access path are not part of the active operating model. Existing draft PRs remain parked unless separately re-scoped and approved.
**Current state and validation log:** [PROJECT_STATE.md](PROJECT_STATE.md)
**Full plan:** [MASTER_PLAN.md](MASTER_PLAN.md)
**Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)
**Runbook:** [RUNBOOK.md](RUNBOOK.md)
**One-link Termux guide:** [docs/TERMUX_ONE_LINK_GUIDE.md](docs/TERMUX_ONE_LINK_GUIDE.md)

Historical test counts and earlier staging-only CI results are not proof of readiness. Use the latest checks on the current staging branch and its associated pull requests as the integration gate. The staging Bridge/queue runner has not been verified as a live production service. Real full-pipeline execution and Drive output publication remain separate approval gates. **Production readiness is not claimed.**

## What It Does

Use the Termux `workspace` launcher as an optional mobile control surface, or open GitHub directly. GitHub Actions runs the actual video pipeline on cloud runners; Termux is not the video-processing runtime. Source media stays in the dedicated Google Drive `INPUT` folder, and separately approved outputs go to `OUTPUT`. Codespaces and Cloudflare are not required.

Pipeline stages (all in cloud):
1. **Whisper Large-v3-Turbo** — extract audio + transcribe → transcript.srt
2. **Visual + Campaign Intelligence** — understand scenes, transcript, and campaign intent before candidate discovery
3. **AI Editorial Intelligence** — discover story candidates and apply Hook/Attention/Reveal/Payoff standards semantically
4. **AI Verifier + Editing Director** — independently verify evidence and create bounded editing directions
5. **Renderer + Adaptive QC** — FFmpeg renders 720x1280; deterministic media checks and AI review assess outputs
6. **Output** — publication to Drive OUTPUT remains separately consent-gated

## Quick Start (Cloud — no Termux required)

1. Upload the source video to Google Drive: `AUTOCLIP_INFINITY/INPUT/`.
2. Open the repository on GitHub and select **Actions → AUTOCLIP INFINITY FULL PIPELINE**.
3. Choose **Run workflow**, enter the exact source filename and a unique job ID.
4. Explicitly enable `confirm_processing` to approve downloading and processing the real video.
5. Enable `confirm_drive_upload` only if you also approve writing the generated output to `AUTOCLIP_INFINITY/OUTPUT/{job_id}/`.
6. Start the workflow and follow its run logs. Results are also preserved as a GitHub Actions artifact.

The separate approvals are intentional: processing and writing to Drive are distinct actions. The workflow checks that the exact source exists, refuses an existing output job directory, and checks available Drive space before upload. The workflow itself executes on GitHub Actions runners.

### Optional Termux workspace launcher

See the [one-link Termux guide](docs/TERMUX_ONE_LINK_GUIDE.md). Termux provides one `workspace` launcher with a project selector and isolated project panels. Selecting AUTOCLIP opens **AI Producer Chat** as the home screen; the chat relays to the existing free-provider AI Router through a staging-guarded GitHub Actions workflow. PROJECT, DRIVE ↻, STATUS, ACTIONS, AUDIT RENDER, and RENDER remain available. Chat does not trigger rendering or Drive writes. Termux does not process video locally or require Codespaces/Cloudflare; GitHub Actions remains the cloud execution engine.

### Optional local CLI (not required)

`scripts/autoclip_cli.py` remains available for users who prefer a command-line controller on a supported computer. It is optional; the cloud workflow can be started directly from GitHub Actions without installing Termux or running commands on an Android phone. Its tests remain in CI.

## Prerequisites

**Cloud (GitHub Actions):**
- The main `cloud-full-pipeline.yml` and read-only `drive-source-preflight.yml` workflows use three split Google Drive secrets: `RCLONE_REFRESH_TOKEN`, `RCLONE_CONFIG_ID`, and `RCLONE_CONFIG_SECRET`. The bootstrap script builds the `gdrive:` remote and hard-locks it to the dedicated `AUTOCLIP_INFINITY` root folder. Do not substitute `RCLONE_CONFIG_CONTENT` for these two workflows.
- `scripts/configure_rclone_from_secrets.py` exchanges the stored refresh token with Google's OAuth token endpoint at workflow start and writes the returned real access token into a permission-restricted rclone config. Refresh is automatic; no recurring manual access-token renewal is needed while the Google refresh token remains valid. The Drive preflight, full pipeline, Cloud Runner, generic staging E2E, ADV150 staging E2E, and quick-setup workflows share this bootstrap. Rclone is installed from its official stable installer rather than the stale Ubuntu package.
- **OAuth project requirement:** avoid Google OAuth consent-screen `External / Testing` mode for a long-lived unattended refresh token; Google expires authorizations for test users after seven days. Use Google Auth Platform `Personal` mode when the project is dedicated to its creator account, or an appropriate production configuration. See [Google OAuth refresh-token limits](https://developers.google.com/identity/protocols/oauth2#expiration) and [Personal mode](https://support.google.com/cloud/answer/15544987).
- The separate `cloud-drive-test.yml` workflow still reads `RCLONE_CONFIG_CONTENT`; it is an optional Drive test path, not the credential interface for the main full pipeline.
- `GROQ_API_KEY`, `GEMINI_API_KEY`, and `OPENROUTER_API_KEY` enable AI verification. Without an available verifier, the pipeline fails closed: candidates are not treated as AI-verified and are not rendered into clips. Configure at least one supported free provider to produce verified clips.
- Access to the repository's Actions tab and permission to run the workflow.

**Source storage:**
- The selected source video must already exist in `AUTOCLIP_INFINITY/INPUT/` on the configured Google Drive remote.
- No Termux installation, Android shell, local Python environment, or phone-side background process is required for the cloud workflow.

## Architecture

    +----------------------+      +----------------------+      +-----------------------+
    | Termux workspace    | ---> | GitHub repository     | ---> | GitHub Actions runner |
    |  mobile project UI  |      |  repository + config  |      |  ephemeral compute     |
    +----------------------+      +----------------------+      +-----------------------+
                                                                         |
                                                                         | manual workflow
                                                                         v
    +----------------------+      +----------------------+      +-----------------------+
    |  Google Drive        | <--> |  GitHub Actions      | ---> |  Actions artifacts    |
    |  INPUT / OUTPUT      |      |  cloud compute       |      |  verified outputs     |
    +----------------------+      |  Whisper + HARP +    |      +-----------------------+
                                  |  AI verify + FFmpeg  |
                                  +----------------------+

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
    |   |-- termux/install.sh    Optional phone workspace launcher setup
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
- Cloud workflow real execution — main pipeline requires `RCLONE_REFRESH_TOKEN`, `RCLONE_CONFIG_ID`, and `RCLONE_CONFIG_SECRET`; at least one free AI provider key is needed for AI-verified clip rendering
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
