# AUTOCLIP INFINITY — CURRENT PROJECT STATE

**Last updated:** 2026-12-27  
**Repository:** `zianrm36-netizen/autoclip-infinity`  
**Main code baseline after docs PR #201 (before this status refresh):** `85d994d07b9e8f7fce8d79fd7c2e3b0e10a91f17`  
**Staging head after PR #205:** `6bcc498dcac9e3a0263624e3aa6ca75749157f85`  
**Status:** Engineering hardening and CI are green on main and staging. Cloudflare deployment workflows are archived on both branches. Real-source QC and publication verification remain open; production readiness is not claimed.

## Current architecture

- GitHub Actions is the cloud execution engine. GitHub Codespaces is optional development access; Termux is an optional remote-control surface only.
- Google Drive remains the media store under the dedicated `AUTOCLIP_INFINITY/INPUT` and `OUTPUT` folders.
- The real-video pipeline uses AI-first editorial discovery, HARP Hook/Attention/Reveal/Payoff policy, evidence verification, Editing Director, FFmpeg portrait rendering, FFprobe/FFmpeg integrity checks, and Adaptive AI QC.
- Free-first dynamic AI routing is retained. The active real-video workflow can route across Groq, Gemini, OpenRouter, and Z.AI when their keys are configured. Provider availability, health, and response validity are evaluated per run; no paid service may be activated without separate approval.
- Cloudflare dashboard/Zero Trust/D1 is not part of the active operating path; production and staging Worker/D1 deploy workflows are archived pending separate explicit approval. Bridge queue execution is optional and manual-only.

## Merged hardening work

### Main branch

- **PR #191:** owner-only GitHub Issues Relay for safe staging dispatch.
- **PR #196:** pinned unpinned Actions, removed shell-template injection, replaced secrets inheritance with explicit secret mapping, and changed scheduled Drive intake to read-only inventory.
- **PR #198:** made the main-branch staging Bridge dispatch manual-only, with exact filename/job ID and separate `run_queue`, `confirm_processing`, and `confirm_drive_upload` approvals; exact Bridge task UUID is captured and claimed.
- **PR #200:** archived legacy HARP v2 clip-engine, single-provider transcription, and old Drive-test workflows outside `.github/workflows`; Actionlint now checks every active workflow.
- **PR #202:** archived production and main-branch staging Cloudflare Worker/D1 deploy workflows pending separate approval.
- **PR #201:** refreshed the main README and current project-state documentation.

Post-merge main checks on `4977e0e`: Full Test Suite, Actionlint, HARP Unit Tests, Bridge Tests, and Workflow Quality/Security Audit all SUCCESS.

### Staging branch

- **PR #193:** removed the commit-marker push execution path from the full pipeline. Processing now requires manual `workflow_dispatch` on staging plus `confirm_processing=true`; Drive OUTPUT requires separate `confirm_drive_upload=true`.
- **PR #194:** AI QC and Editing Director now accept fenced/embedded JSON while retaining strict schemas, and each stage has one bounded schema-repair retry through the existing AI Router. Exhausted/malformed responses remain fail-closed; retry counts and diagnostics are recorded.
- **PR #197:** scheduled intake helper is strictly read-only; actual intake processing requires `--confirm-processing` and one exact `--video-file`.
- **PR #199:** staging queue claims require manual dispatch, `run_queue=true`, both separate consents, and an exact Bridge task UUID passed as `CLOUD_AGENT_TASK_ID`. FIFO queue claims are disabled.
- **PR #203:** archived the staging Cloudflare Worker/D1 deployment workflow pending separate approval.
- **PR #204:** updated the Cloud Runner contract test to assert that the staging deployment workflow is archived and not active.
- **PR #205:** archived the remaining production deploy and legacy Drive-test workflows from staging; no Cloudflare deploy workflow remains active in either branch.

Post-merge staging checks on `6bcc498d`: Pipeline Tests, Bridge Tests, Cloud Runner validation, Actionlint, and Workflow Quality/Security Audit all SUCCESS.

## Dispatch and safety verification

- Owner-only relay run [#52136541507](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52136541507) completed SUCCESS.
- Safe staging dispatch [run #64](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52136558193) completed `skipped`, as expected with `confirm_processing=false` and `confirm_drive_upload=false`.
- Scheduled INPUT inventory run [#52137433941](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52137433941) completed SUCCESS. The scan-only path did not install FFmpeg/media dependencies, download source video, render, or write Drive OUTPUT.
- The main-branch Bridge dispatch push run [#52137433931](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52137433931) failed during local validation before Drive configuration or Bridge task creation. PR #198 removed its push trigger; no source was processed by that run.
- The staging queue-runner push validation [#52138344375](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52138344375) completed SUCCESS with Drive setup, queue claim, and processing steps all skipped.

## Real-source status

- Real-source staging run [#52121446429](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52121446429) downloaded and transcribed a source, rendered one vertical MP4, and passed technical media checks.
- Adaptive AI QC returned `review` after a `ValueError`; Editing Director returned unavailable. The generated clip was not eligible for publication and no Drive OUTPUT upload occurred.
- PR #194 improves malformed-response recovery and diagnostics, but there has not yet been a fresh real-source run after that fix. A real MP4 with QC `passed` remains unverified.
- Synthetic tests do not prove live AI provider behavior, real-source editorial quality, or real Drive publication.

## Remaining release gates

1. Obtain fresh explicit approval to process one exact real source with `confirm_processing=true`. Keep `confirm_drive_upload=false` for the first verification run so the result stays in GitHub artifacts.
2. Verify Editing Director success, AI QC `passed`, clip count, duration, subtitles, portrait dimensions, audio/video decode, and the actual MP4 contents.
3. If QC passes, obtain separate explicit approval for `confirm_drive_upload=true`, then verify Drive OUTPUT file identity/hash and folder structure.
4. Production deployment and any paid service remain unauthorized until separately approved.

## Non-negotiable safety controls

- Never infer current processing or upload consent from an older approval.
- No automatic scheduled real-video processing. Scheduled intake is inventory-only.
- No Drive OUTPUT write without `confirm_drive_upload=true`.
- No production deploy or paid service without explicit approval.
- Do not merge the divergent main/staging histories wholesale. Keep changes scoped to reviewed PRs.

## Historical audit notes

The dated audit notes below are preserved for traceability. They describe earlier milestones and are superseded by the current status above.

## M1.3b Audit Findings — Local ENGINE Pipeline (2026-12-20)
- ENGINE/ at /sdcard/AUTOCLIP/ENGINE (UNTRACKED)
- 7 scripts: clean_subtitle.py, split_subtitle.py, harp_engine.py (v1), harp_engine_v2.py (SRT keyword: HOOK/ATTENTION/REVEAL/PAYOFF), renderer.py (v1), renderer_v2.py, renderer_v2_backup.py
- ENGINE/INFINITY/ mirrors repo root (infinity_core.py, provider_scanner.py, .gitignore IDENTICAL)
- state.json: status=ready, providers=kaggle/google_colab/huggingface, no jobs sent
- autoclip.py = old-gen 30s vertical clip via ffmpeg
- TRANSCRIPT/FINAL: FULL_VIDEO -> CLEAN -> SPLIT -> TEST_EARLY_1500MS chain
- PRESET/, SELECTED/ = empty placeholders
- TEMP/: audio.wav 38MB, ALIGN_TEST.json/wts, CHUNKS/
- VALIDATION/ source NOT FOUND in repo or ENGINE (unresolved)
- TWO HARP implementations:
  - scripts/harp/analyzer.py (repo): visual scene detection (ffprobe/ffmpeg)
  - ENGINE/harp_engine_v2.py (local): SRT keyword heuristics

## Strategy Decision (2026-12-20)
- FULL CLOUD pipeline. Termux = control only.
- ALL local ENGINE scripts migrated to cloud (M5), THEN deleted locally ONLY after cloud parity proven (M5.8 -> M5.9).
- Local legacy archive backed up to repo first (M1.3c -> legacy/engine/).


## M2 Closure Summary (2026-12-20)
- M2 CLOSED: full AI Router stack working
- 3 providers live-verified via router_smoke.py:
  - Groq (openai/gpt-oss-20b) — 679ms
  - Gemini (gemini-3.5-flash-lite) — 4804ms
  - OpenRouter (openrouter/free) — 1410ms
- Dropped: Cerebras (paid), HF (paid — Inference Providers require credits)
- .env local populated (chmod 600, gitignored), .env.example in repo
- router_smoke.py verifies 3/3 providers = ALL PROVIDERS OK
- GitHub Secrets deferred to M3/M5 (cloud workflows will need them)
- Tests: 24/24 pass


## M3.1 Findings (2026-12-20)
- router/persistence.py: save_state (atomic tmp+replace) + load_state (graceful corrupt)
- ProviderState: to_dict() + from_dict() methods
- AIClipRouter: state_path param (optional), auto-load at init, auto-persist after route_call via try/finally
- Corrupt state file -> graceful fallback to fresh state (no crash)
- Tests: 30 total (24 existing + 6 new persistence tests), all pass


## M3.2 Findings (2026-12-20)
- ProviderState.last_reset_day field (YYYY-MM-DD UTC, '' = not tracked)
- reset_daily_quota(today=None) sets last_reset_day, resets quota_hits_today, reopens quota-OPEN
- AIClipRouter.maybe_daily_reset(today=None) iterates all states, resets on day change
- Auto-called at start of route_call (before _route_call_inner)
- Persisted via state.json (backward compatible: old state files without last_reset_day load as '')
- Non-quota OPEN (rate_limit) not reopened by daily reset (only quota-OPEN)
- Tests: 37 total (30 + 7 daily reset), all pass


## M3.3 Findings (2026-12-20)
- logging_json.py: log_event() now writes JSON line to stdout AND optional file
- set_log_file(path) + get_log_file() helpers; None/'' disables
- _append_file() auto-mkdir parent, silent-fail on OSError (logging must never crash)
- config.py: log_file field + AI_ROUTER_LOG_FILE env (empty/'none' -> None)
- core.py __init__: auto set_log_file if config.log_file set
- Log file is *.log -> already gitignored (never committed)
- Tests: 43 total (37 + 6 logging), all pass


## M3.4 Findings (2026-12-20)
- scripts/router_live_failover_test.py created — 4 live scenarios (real HTTP, no mocks)
- T1 all healthy: Groq 712ms OK
- T2 groq dead URL: ConnectionError -> DEGRADED -> Gemini 871ms OK (cascade works)
- T3 all down: AllProvidersExhausted with 3 reasons
- T4 persistence: DEGRADED groq survives router restart via state_path
- Uses kill_provider() subclass trick (base_url override to 127.0.0.1:1) for fast outage sim
- Minor cosmetic: call_fail logs provider_status_after before on_failure() — switch event shows correct DEGRADED
- Tests: 43 unit tests pass + 4 live scenarios PASS


## M3.5 Findings (2026-12-20)
- scripts/router_smoke.py: env fallback added — works with .env OR process env (GitHub Secrets)
- .github/workflows/cloud-router-health.yml created (71 lines):
  - workflow_dispatch manual trigger + job_id input (default HEALTH-001)
  - checkout + Python 3.11 + pip install -r requirements.txt
  - verify 3 secrets present (fail fast with ::error:: annotation)
  - run scripts/router_smoke.py (3 providers live)
  - upload logs/router_health_{job_id}.log artifact (retention 3d)
- Secrets NOT set in GitHub yet — file-only, live execution deferred to M6/M7
- All 6 existing workflows untouched (only new file added)


## M3 Closure Summary (2026-12-20)
- M3 CLOSED: AI Router production-ready + observability
- M3.1 State persistence — state.json save/load, restart-safe (6 tests)
- M3.2 Daily reset scheduler — UTC day change, quota reopen (7 tests)
- M3.3 Log file output — JSONL to disk, env-configured (6 tests)
- M3.4 Live failover — 4/4 PASS (real HTTP, ConnectionError cascade, exhaustion)
- M3.5 Health check workflow — cloud-router-health.yml (file-only, secrets deferred)
- Tests: 43 unit tests + 4 live scenarios PASS
- No regressions: M2's 24 tests still pass
- GitHub Secrets (3 API keys) deferred to M6/M7 (workflow ready, will fail at secrets check until set)


## M4.3 Findings (2026-12-20) — Story Analyzer v3.2 Stabilization
- Root cause: v3.1 over-fitted to motor restoration video (12 candidates, PAYOFF=1)
- Backup v3.0 had false positives from keywords 'baru'/'terima' (35 candidates inflated)
- Fix v3.2: hybrid HARP_RULES — union phrases from v3.0 generic + v3.1 specific
- Moved 'terima kasih' from PAYOFF -> CTA (correct category)
- Added safe PAYOFF keywords: selesai, keren, mantap, berhasil, puas
- Kept v3.1 tightened keyword sets (no 'baru'/'terima' false positives)
- Result on transcript.srt: 20 candidates (was 12), 5 categories populated, 3 sequences
- Version bumped 3.1 -> 3.2
- Test suite: 18 tests (SrtParser 5, Scoring 5, AnalyzeSegments 4, BuildSequences 2, MainIntegration 1, RealTranscript 1), all pass
- AI verification deferred to M5.3 (heuristic -> AI verify approach)


## M4.4 Findings (2026-12-20) — Anti Over-Fit Verification
- 3 fixture SRT created (scripts/harp_v3/fixtures/):
  - cooking_tutorial.srt (non-motor, 10 segments)
  - tech_review_mixed.srt (Indonesian+English mix, 10 segments)
  - short_vlog.srt (minimal, 5 segments)
- 8 fixture tests (test_fixtures.py):
  - Cooking: all 5 categories populated + complete sequence
  - Tech mixed: HOOK/REVEAL/PAYOFF/CTA present + >=4 candidates
  - Short vlog: HOOK+CTA present + >=2 candidates
- All 8 tests pass -> v3.2 confirmed anti over-fit (works on non-motor content)
- English-only phrases not matched (acceptable — Indonesian rules only)
- Total harp tests: 26 (18 unit + 8 fixture), router 43, grand total 69


## M4 Closure Summary (2026-12-20)
- M4 CLOSED: Story Analyzer v3.2 stabilized
- Root cause fixed: v3.1 over-fitted to motor content (12 candidates, PAYOFF=1)
- Hybrid HARP_RULES: union v3.0 generic + v3.1 specific phrases
- Moved 'terima kasih' PAYOFF -> CTA
- Added safe PAYOFF keywords (selesai, keren, mantap, berhasil, puas)
- Kept v3.1 tightened keyword sets (no 'baru'/'terima' FP)
- Result: 20 candidates on transcript.srt (was 12), 5 categories, 3 sequences
- Anti over-fit proven: works on cooking/tech/vlog fixtures
- Tests: 26 harp (18 unit + 8 fixture) + 43 router = 69 total, all pass
- AI verification deferred to M5.3 (heuristic -> AI verify)


## M5.2 Findings (2026-12-20) — Cloud Renderer
- scripts/pipeline/renderer.py created (128 lines)
  - select_clips: top by rule_score, dedupe min_gap 45s, max_clips 5, chrono-sort
  - build_ffmpeg_command: 720x1280 vertical crop + libx264 veryfast CRF 24 + aac 128k + faststart
  - render_clip: run ffmpeg subprocess, handle timeout/missing/error
  - render_all: orchestrate, return JSON-friendly metadata
- scripts/pipeline/__init__.py + test_renderer.py (203 lines, 20 tests)
- Patch fix: patch.object(R, ...) instead of string path (module identity)
- Total tests: 43 router + 26 harp + 20 pipeline = 89
- Simplified v1: no subtitle burn-in (per M5 decision)
- Output naming: {CATEGORY}_{index:02d}_{start}s.mp4


## M5.3 Findings (2026-12-20) — AI Verification Layer
- scripts/pipeline/ai_verifier.py (181 lines):
  - build_prompt: single batch prompt, 5 categories + candidate list + JSON schema
  - parse_response: strips markdown fences, extracts JSON, validates results field
  - verify_candidates: calls router.route_call once (batch), filter verified && confidence >= 7
  - fallback: router error / fail / empty / parse error -> heuristic-only (ai_verified=false)
  - tracks ai_provider_used via states last_success_ts
- 28 tests (build_prompt 4, parse_response 10, verify_candidates 13, integration 1)
- Pipeline tests total: 48 (20 renderer + 28 ai_verifier)
- Grand total: 43 router + 26 harp + 48 pipeline = 117 tests
- Batch 1-call approach: quota-efficient (1 call/video vs 20 per-candidate)


## M5.4 Findings (2026-12-20) — Pipeline Orchestrator
- scripts/pipeline/full_pipeline.py (250 lines)
  - run_pipeline: validate -> parse SRT -> story analyze -> AI verify (opt) -> render -> report
  - validate_inputs, build_story_report, _write_report helpers
  - Status branches: completed / completed_partial / completed_no_candidates / completed_no_verified_candidates / failed / failed_render
  - Router optional (None -> heuristic-only, ai_verified=False, fallback=no_router_provided)
  - Whisper external (transcript SRT must exist, not run inside orchestrator)
- scripts/pipeline/test_full_pipeline.py (299 lines, 17 tests)
  - Validation (3), build report (1), early failures (4), full flow (9)
- Pipeline tests total: 65 (20 renderer + 28 ai_verifier + 17 full_pipeline)
- Grand total: 43 router + 26 harp + 65 pipeline = 134 tests
- Report JSON structure: OUTPUT_DIR/{story_candidates, verified_candidates, clips/, pipeline_report}.json


## M5.5 Findings (2026-12-20) — Unified Workflow
- .github/workflows/cloud-full-pipeline.yml (215 lines, 11 steps):
  1. Checkout repo
  2. Python 3.11 setup
  3. apt install ffmpeg rclone
  4. pip install faster-whisper av requests
  5. Configure Drive via RCLONE_CONFIG_CONTENT
  6. Download video from Drive INPUT (basename validation)
  7. Extract audio 16kHz mono wav
  8. Whisper large-v3-turbo -> transcript.srt + .txt + whisper_report.json
  9. Run pipeline (conditional router build if keys present, else heuristic-only)
  10. Upload out/PIPELINE -> Drive OUTPUT/{job_id}/PIPELINE
  11. Upload artifact (retention 7d)
- Bug fixed during build: 'from router import build_router' -> 'from router.adapters import build_router'
- Secrets needed: RCLONE_CONFIG_CONTENT (existing) + GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY (pending)
- Graceful fallback: no keys -> router=None -> heuristic-only (ai_verified=False)
- Output structure: OUTPUT/{job_id}/PIPELINE/{transcript.srt, transcript.txt, whisper_report.json, story_candidates.json, verified_candidates.json, pipeline_report.json, clips/*.mp4}
- Workflow not yet executed (secrets pending) — M5.6 smoke test will need secrets setup


## M5.6 Findings (2026-12-20) — Smoke Test (Local, Real ffmpeg)
- Synthetic test setup: 60s testsrc 1280x720 + 12-segment SRT (all 5 categories)
- Pre-scan: 12 segments -> 9 candidates (all 5 categories populated)
- MockAdapter: verify all 9 with confidence 9
- Full pipeline: status=completed, ai_verified=True (groq), 5.75s duration
- Real ffmpeg render: 1 clip PAYOFF_01_26s.mp4 (292 KB, 720x1280 h264, aac 44.1kHz)
- Note: only 1 clip due to min_gap_seconds=45 (test video 60s -> only PAYOFF at 26s qualifies; next top starts within 45s gap)
  - Not a bug: gap logic working as designed for short videos
- Cleanup: ~/m56_smoke removed (~1.6 MB freed)


## M5.7 Findings (2026-12-20) — Parity Verification (Documented)
No separate parity test created — evidence already documented:
- M4.3: v3.2 vs v3.0 backup comparison (12 vs 35 -> 20 candidates, categories populated)
- M4.4: anti over-fit proof (3 fixtures: cooking/tech/vlog all pass)
- M5.1: legacy renderer analysis (intentional deltas: burn-in subtitle, keyword-only HARP)
- M5.6: real ffmpeg render verified (720x1280 h264, 9s, 292KB)
Conclusion: cloud pipeline has feature parity where intended (simplified v1 no burn-in)


## M5 Closure Summary (2026-12-20)
- M5 CLOSED: Full cloud pipeline complete + local legacy deleted
- M5.1 Legacy renderer analysis — DONE
- M5.2 Cloud renderer (ffmpeg clip cutting) — DONE (128 lines, 20 tests)
- M5.3 AI verification layer (batch verify, fallback) — DONE (181 lines, 28 tests)
- M5.4 Pipeline orchestrator (validate/analyze/verify/render/report) — DONE (250 lines, 17 tests)
- M5.5 Unified workflow cloud-full-pipeline.yml — DONE (215 lines, 11 steps)
- M5.6 Smoke test — DONE (60s synthetic video, real ffmpeg, 1 clip 720x1280 verified)
- M5.7 Parity verification — DONE (documented via M4.3+M5.1+M5.6)
- M5.8 Delete local legacy — DONE (ENGINE/ 45KB + autoclip.py 1KB deleted)
- Archive intact: legacy/engine/ (8 scripts + README) on GitHub
- Test suite: 43 router + 26 harp + 65 pipeline = 134 tests, all pass
- Secrets pending: GROQ/GEMINI/OPENROUTER_API_KEY in GitHub (workflow ready)


## M6.1 Findings (2026-12-20) — AUTOCLIP CLI
- scripts/autoclip_cli.py (361 lines):
  - 4 subcommands: submit, status, fetch, list
  - Env config: GITHUB_TOKEN, GITHUB_REPO, DRIVE_REMOTE
  - Job store: ~/.autoclip_jobs.json (atomic tmp+replace save)
  - GitHub API via requests (workflow_dispatch + list runs)
  - rclone subprocess for upload/download
  - job_id validation (A-Za-z0-9._-)
- scripts/test_autoclip_cli.py (~350 lines, 35 tests)
  - Foundation (env, jobs store, config): 12 tests
  - Helpers (GitHub API + rclone): 10 tests
  - Commands (validate, list, submit, fetch, status): 13 tests
- Patch fix: patch("scripts.autoclip_cli.X") -> patch.object(CLI, "X")
  - Module identity mismatch (autoclip_cli vs scripts.autoclip_cli)
  - After fix: zero real network calls during test
- Side-effect cleanup: v.mp4 (1-byte dummy from broken-patch test) removed from Drive INPUT
- Usage: python3 scripts/autoclip_cli.py <submit|status|fetch|list> [args]
- GITHUB_TOKEN needed: PAT classic with 'workflow' scope (for workflow_dispatch)
- yt-dlp / URL support: deferred to M7/M8


## M6 Closure Summary (2026-12-20)
- M6 CLOSED: Cloud Orchestration & Termux CLI complete
- scripts/autoclip_cli.py (361 lines) — 4 subcommands:
  - submit: upload video -> Drive INPUT + trigger workflow_dispatch
  - status: local job record + recent GitHub runs
  - fetch: download OUTPUT/{job_id}/PIPELINE to local
  - list: local job records view
- Job store: ~/.autoclip_jobs.json (atomic save)
- Config via .env: GITHUB_TOKEN, GITHUB_REPO, DRIVE_REMOTE
- 35 tests (foundation 12, helpers 10, commands 13), all pass
- Side-effect cleanup: v.mp4 dummy removed from Drive INPUT after broken-patch incident
- Patch pattern fixed: patch.object(CLI, ...) instead of string path
- Deferred: yt-dlp URL support (M7/M8), GitHub PAT setup (manual user action), GitHub Secrets (3 AI keys)
- Cumulative tests: 43 router + 26 harp + 65 pipeline + 35 cli = 169 tests


## M7 Closure Summary (2026-12-20)
- M7 CLOSED: End-to-End Testing complete (all 169 tests pass)
- M7.1 Fixtures: 3 synthetic videos (30s/120s/300s) + SRTs (6/20/30 segments)
  - Videos gitignored (7.5 MB), SRTs tracked (4 KB)
- M7.2 Real E2E (Groq via .env):
  - short: 6 cand -> 5 verified -> 1 clip, ai_verified=true, 4.87s
  - medium: 15 cand -> 8 verified -> 3 clips, ai_verified=true, 23.74s
  - long: 38 cand -> parse_error (truncated), fell back to heuristic
- M7.2b Fix: max_tokens=4096 added to openai_compat payload
  - Long retry: 38 cand -> 26 verified (12 rejected), ai_verified=true
- M7.3 Failover: groq dead (dead URL) -> gemini alive
  - Initial: gemini truncated -> added maxOutputTokens=4096
  - Then: thinkingBudget=0 caused 400 (diagnostic 5-variant test)
  - Then: removed thinkingConfig, kept responseMimeType=json
  - Final: ai_verified=true, provider=gemini, 5 verified, 1 rejected
- M7.4 Regression: 43 router + 26 harp + 65 pipeline + 35 cli = 169/169 pass
- M7.5 Cleanup: 6 temp dirs removed (~3.5 MB)
- Key bug fixes: max_tokens (OpenAI-compat), maxOutputTokens+responseMimeType (Gemini)
- AI verifier debug logging added (stderr on parse error)


## M8 Closure Summary (2026-12-20) — v1.0.0 RELEASE
- M8 CLOSED: Production Hardening & Handoff complete
- Docs delivered:
  - README.md (180 lines, 12 sections — current state v1.0)
  - ARCHITECTURE.md (227 lines — system design, AI router deep dive)
  - RUNBOOK.md (191 lines — setup, daily use, troubleshooting, emergency)
  - POSTMORTEM.md (111 lines — M1-M7 journey, lessons learned)
- Release: tag v1.0.0 (final merge to main)
- Tests: 169/169 pass (43 router + 26 harp + 65 pipeline + 35 cli)
- Providers: 3 live (Groq, Gemini, OpenRouter)
- Deferred to v1.1: yt-dlp URL support, monitoring, cloud secrets setup, subtitle burn-in, visual scene detector, multi-language

## Next Steps (v1.1 backlog)
- GitHub Secrets setup for cloud real execution
- GITHUB_TOKEN for CLI submit
- yt-dlp URL support
- Monitoring & alerting
- See POSTMORTEM.md Known Gaps section

- M2.5: Config & secrets — API key setup (Termux .env + GitHub Secrets)

## M2.4 Findings (2026-12-20)
- 3 adapters: Groq, OpenRouter (OpenAI-compat via base), Gemini (custom) — Cerebras + HF removed
- registry.py: build_adapters() + build_router()
- Tests: test_router (12), test_adapters (7), test_integration (6) = 25 total, all pass
- Full 3-provider cascade verified: 429->500->401->200 (OPEN/DEGRADED/DISABLED/HEALTHY)
- HF 503 -> model_loading reason -> DEGRADED
- M2.5 prerequisite: user registers 3 free accounts + keys in .env (Termux) + GitHub Secrets (cloud)

## M2.3 Findings (2026-12-20)
- router/ package created (core, state, config, errors, logging_json, adapters/base, adapters/mock)
- router/tests/test_router.py: 12 tests T1-T12, all pass (0.017s)
- AIClipRouter.route_call orchestrates failover per docs/FAILOVER_DESIGN.md
- MockAdapter for tests (no network, no API keys)
- infinity_core.py untouched (legacy stub remains)
- JSON logs emitted via log_event (one line per event)

## M2.2 Findings (2026-12-20)
- docs/FAILOVER_DESIGN.md created (149 lines)
- Provider state model: HEALTHY / DEGRADED / OPEN / DISABLED
- Error -> action mapping (429 short->retry, 429 long->switch, 401/402/403->disable, 400->fatal)
- Circuit breaker: DEGRADED->OPEN after 3 failures, 60s cooldown
- Backoff: 1.5^attempt cap 8s + jitter
- JSON logging schema defined (ts, event, provider, attempt, http_status, latency_ms, action, reason)
- Config env vars: AI_ROUTER_ORDER, AI_ROUTER_MAX_RETRIES, AI_ROUTER_TIMEOUT_S, AI_ROUTER_LOG_JSON
- 12 test cases T1-T12 for M3 validation

## M2.1 Findings (2026-12-20)
- docs/PROVIDER_INVENTORY.md created (114 lines)
- 3 providers ranked: Groq -> Gemini -> OpenRouter (Cerebras + HF dropped — both require payment)
- Error code matrix defined (input for M2.2 state machine)
- Env var naming: GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY
- Signup checklist ready (user manual action before M2.5)
- Reality check documented: no provider is unlimited+free+fast; router combines quotas
  - Review .gitignore coverage
  - Decide: fetch TRANSCRIBE-RESTORASI-002 to local?
  - Investigate VALIDATION/ source (unresolved)

## M1.3 Audit Findings (2026-12-20)
- PROCESSING/ = empty (placeholder for cloud workflow)
- VALIDATION/ = validation_visual.pdf (477 KB) + bagian_01-03.jpg (110-160 KB each)
  - Timestamp 03:22-03:37, Dec 20
  - Source script/workflow UNKNOWN (not in 6 existing workflows)
  - Hypothesis: local Termux run or hidden script
- INPUT/autoclip_test.txt = "AUTOCLIP CLOUD ONLINE" (connectivity marker, not URL)
- OUTPUT/TRANSCRIBE-RESTORASI-002/TRANSCRIPTION/:
  - transcript.srt (30.6 KB), transcript.txt (16.2 KB), report.json (127 B)
  - Timestamp 05:06:37 Dec 20 — Whisper cloud run success
  - Not yet fetched to local (autoclip_sync.sh not run since)
- Drive-only: PROCESSING/, VALIDATION/
- Not-yet-local: OUTPUT/TRANSCRIBE-RESTORASI-002/

## M1.2 Audit Findings (2026-12-20)
- Tools: Python 3.14.10, rclone v1.76.1-termux, ffmpeg 9.1, git 2.56.1
- Storage: /storage/emulated/0/AUTOCLIP (~/storage/shared/AUTOCLIP)
- Drive: 15 GiB total, 862.59 MiB used, 13.312 GiB free
- Drive root: INPUT, OUTPUT, PROCESSING, VALIDATION
- Local root: ANALYSIS, ENGINE, INPUT, OUTPUT, PRESET, SELECTED, TEMP, TRANSCRIPT
- Drift: sync script only syncs INPUT & OUTPUT
- Anomaly: local weird file 'autoclip.pypython autoclip.py' (identical to autoclip.py) — untouched
- Anomaly: local CLIP_ENGINE_004 (underscore) vs Drive CLIP-ENGINE-004 (dash)


---

## Current Cloud-Only Status — 2026-12-24 (supersedes older operational notes)

- **Operating constraint:** no Termux, Android scripts, or phone-side processing. Control and compute remain in cloud/GitHub Actions.
- **PR #52 merged:** `5a632eed5130538f97ccfc11cd386ba5edabbc4b` (cloud clip-engine OAuth hardening, preliminary HARP v2 ranking, OUTPUT overwrite guard, HARP unit tests).
- **Drive OAuth:** the three repository secrets `RCLONE_CLIENT_ID`, `RCLONE_CLIENT_SECRET`, and `RCLONE_REFRESH_TOKEN` were validated by a read-only rclone quota/INPUT check. Dedicated root folder is `AUTOCLIP_INFINITY`.
- **Follow-up hardening branch:** `cloud-only-drive-hardening-20261224`.
  - Updates the primary `cloud-full-pipeline.yml` to use the validated OAuth secret set and the dedicated Drive root.
  - Adds read-only quota/INPUT/OUTPUT preflight and rejects an existing OUTPUT job ID before processing.
  - Keeps a second collision guard immediately before upload.
  - Pins checkout to a reviewed commit and disables persisted checkout credentials.
  - Updates README instructions to a cloud-only GitHub Actions operating path.
- **Not yet merged:** follow-up branch above requires review/PR before it reaches `main`.
- **Not run:** no source video has been processed by the updated full pipeline; no OUTPUT has been written or modified by these changes.
- **Validation boundary:** HARP v2 unit tests pass, but the full Whisper → HARP v3.2 → optional AI Router → renderer → Drive path has not yet had a real-video end-to-end run.
- **HARP limitation:** visual HARP v2 is preliminary signal ranking (scene-change density + active-audio ratio), not semantic HOOK/ATTENTION/REVEAL/PAYOFF understanding.
- **Next safe steps:** validate workflow syntax and inspect the final diff, then open a review PR. Real-video execution and Drive output require separate explicit approval.


### Follow-up CI verification — 2026-12-24

- Added a full cloud CI test workflow covering router, Story Analyzer v3.2, pipeline modules, legacy CLI regression tests (without device access), and visual HARP v2.
- Full test suite run `51523158486`: **SUCCESS**.
- HARP unit test run `51523158343`: **SUCCESS**.
- Both runs tested branch head `b7735eb6f1ccf4d8c11081f35632f791009311e0`.
- Drive preflight now enforces a minimum 1 GiB free-space reserve and normalizes directory listing suffixes before collision checks.
- The separate `workflow-quality-security.yml` run reports failure with zero jobs returned by the Jobs API; this is not the unit-test workflow and remains an unresolved workflow-status anomaly.
- PR #53 remains draft/unmerged. No real-video processing or Drive output has been performed.


---

## Stability & Fusion Checkpoint — 2026-12-24

### Verified repository/CI state

- PR #54 (`research/open-source-fusion-audit-20261224`) remains draft and unmerged. Its latest head at this checkpoint is `ddc7d16237827f63963ec7680d20e1855997341d`.
- On that PR head, GitHub Actions Full Test Suite run `51535411322` passed; HARP Unit Tests run `51535411325` passed; Cloud Workflow Lint run `51535411311` passed.
- PR #55 (`bridge/chat-adapter-readonly-staging`) remains draft and unmerged, targeting `cloud-agent-integration-staging`. Bridge Tests run `51533015400` passed on head `82fd916d986b9308acf1e9b0d30168f531f19ade`.
- Workflow Quality/Security run `51535401356` reports failure, but the GitHub Jobs API returned no jobs. Root cause is unresolved; do not report this check as passed.

### Fusion decisions

- Keep the existing Whisper + HARP v3.2 + AI Router + FFmpeg cloud pipeline as the processing core; do not replace working components merely to copy another repository.
- Reuse external open-source projects selectively by capability, license, maintenance, security, and total cost. Do not import entire apps or expose broad shell/browser/file tools to AUTOCLIP.
- Nusantara Bots, OpenAgent Android, and Agora are reference candidates only. They do not currently satisfy the full no-key/no-card/no-hosting-cost requirement; Nusantara Bots requires a user-supplied model endpoint/API key and companion server for MCP-backed features.
- The leading control-surface direction remains a Cloudflare-hosted installable PWA + Worker + remote MCP, but it is design-only and has not been deployed. Workers AI free quota is finite; quota exhaustion must fail closed with no paid fallback.

### Not production-ready yet

- No one-tap Android application is deployed or connected to AUTOCLIP.
- No remote MCP endpoint is deployed or connected to the Bridge.
- No production Cloudflare resources, Access policies, service tokens, or secrets have been configured in this checkpoint.
- No new real video has been processed and no Drive INPUT/OUTPUT data has been changed by this checkpoint.
- The full real-media path has not been proven end-to-end after the current cloud hardening changes.

### Required release gates

1. Diagnose the Workflow Quality/Security run anomaly and re-run relevant CI on the final combined candidate branch.
2. Complete security review of Bridge Access JWT/service-token identity handling and the read-only MCP adapter.
3. Build/test the PWA and remote MCP prototype with synthetic fixtures; confirm all paid fallbacks are disabled.
4. Obtain explicit approval for account authentication, OAuth/secret setup, Access policy changes, and Drive read-only connection.
5. Obtain separate explicit approval for one controlled real-video test; preserve source INPUT and existing final OUTPUT.
6. Review the release candidate before merge or production deployment; those actions remain approval-gated.


### Verified changes — 2026-12-24 (latest)

- PR #58 merged to `main` as `15205a327018c1c9a07abc232c936e3aaca15a74`: the existing Whisper SRT is now passed to the renderer and burned into each clip. Clip timestamps are shifted to the source timeline for subtitle selection, then reset for the encoded clip. FFmpeg filter paths are escaped and a missing subtitle file fails closed.
- PR #58 added a synthetic FFmpeg integration test that generates a source video, renders a vertical clip with subtitles, and verifies dimensions, audio, and duration using ffprobe. Full Test Suite, HARP Unit Tests, and actionlint passed on the PR and on main after merge.
- PR #56 merged to `main` as `748f61a5ac66cddbbb8ba8c45c11f5d74b91d0f2`: Drive publication now requires pipeline status exactly `completed` and a positive integer `clips_rendered`; partial, empty, or failed results are blocked. Main Full Test Suite, HARP Unit Tests, and actionlint passed after merge.
- PR #18 merged to `recovery-engine-staging` as `ca3f33f23327cc2fc7258126772f559b1e202354`. Before merge, its head passed Pipeline Tests, Cloud Runner validation (22 tests), Bridge Tests, workflow syntax validation, and workflow security audit.
- PR #18 fixes the Cloud Runner Drive path composition for the immutable dedicated root: `gdrive:` is the configured root, with `INPUT` and `OUTPUT` directly beneath it. The previous `gdrive:/OUTPUT` composition was invalid and is now covered by the expected remote-path tests.
- Staging workflows now construct the rclone config from existing OAuth client ID, client secret, and refresh-token secrets; validate the serialized token and immutable root folder ID; and keep config files private. No secret values or permissions were changed.
- The legacy one-off ADV150 workflow no longer triggers on pushes. Processing and Drive publication require manual dispatch with separate `confirm_processing` and `confirm_drive_upload` inputs, both defaulting to false.
- No real source video was processed and no Drive INPUT/OUTPUT was changed during these code changes. No Cloudflare Worker/D1 deployment was run.

### Current release gates

1. Deploy the isolated Bridge staging Worker from the approved staging branch after its exact-commit CI is green.
2. Run one controlled real-video E2E only after the exact source, unique job ID, and Drive OUTPUT write are explicitly approved.
3. Inspect clip content, subtitle timing/readability, HARP selection, reports, success manifest, and remote SHA-256 checksums.
4. Resolve any real-media defects and repeat until the complete path passes without overwriting existing Drive data.
5. Finish Personal Workplace dashboard/read-only API/MCP integration after the core MVP is proven.
6. Production deployment remains separate from staging and requires a final release review.

**Readiness decision:** main has the subtitle and publication-safety fixes; the Cloud Runner is merged into the staging recovery branch. Production readiness is not claimed until staging deployment and real-video E2E validation pass.


### Staging deploy attempt — 2026-12-24 (latest)

- The test-first staging release workflow passed Bridge Worker/recovery tests, AI Router, HARP, pipeline/renderer integration, Cloud Runner, actionlint, and zizmor.
- Deployment then stopped at the pre-D1 secret validation gate because `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, and `CF_ACCESS_ALLOWED_EMAILS` are not configured as GitHub Actions secrets.
- Cloudflare API token, Account ID, and Bridge shared secret were present. The D1 selector import issue from the earlier attempt was fixed by invoking it as `python -m scripts.deploy.select_d1_database`.
- The latest attempt stopped before D1 inventory/creation, migration, and Worker deployment. No Cloudflare resource or Drive data was changed by this attempt.
- Required user action: add the three Cloudflare Access secrets directly in repository Actions secrets. `CF_ACCESS_ALLOWED_EMAILS` is a comma-separated allowlist; the Worker normalizes emails to lowercase and fails closed when Access config is incomplete.
- After the secrets are present, rerun the staging release workflow. Production deployment and real-video E2E remain separate gates.
