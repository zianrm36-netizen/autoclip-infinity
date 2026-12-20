# AUTOCLIP INFINITY — Post-Mortem (M1–M7)

**Date:** 2026-12-20
**Author:** Development retrospective
**Related:** [PROJECT_STATE.md](PROJECT_STATE.md), [MASTER_PLAN.md](MASTER_PLAN.md)

## Executive Summary

From initial repository audit (M1) to v1.0 release candidate (M8). 8 milestones, 169 tests, 3 AI providers with failover, full cloud pipeline, Termux CLI.

**Key outcomes:**
- Full cloud migration: local legacy ENGINE deleted, all compute in GitHub Actions
- AI Router: 3 free providers (Groq, Gemini, OpenRouter) with automatic failover
- Story Analyzer v3.2: hybrid heuristic rules, anti over-fit verified
- Cloud pipeline: Whisper → analyze → AI verify → ffmpeg render → Drive
- Termux CLI: 4 commands (submit/status/fetch/list)
- 169 tests passing across 4 suites

## Journey — Milestone by Milestone

### M1 — Audit & Foundation
- Audited repo structure, 6 workflows, root files
- Discovered `scripts/` untracked, 7 legacy ENGINE scripts, 2 HARP implementations
- **Key decision:** Full cloud strategy (delete local legacy after parity)
- Created `PROJECT_STATE.md`, `MASTER_PLAN.md`, `README.md`, `requirements.txt`
- Backup checkpoint branch `checkpoint/m1-audit`

### M2 — AI Router: Design & Skeleton
- Researched free AI providers, documented `docs/PROVIDER_INVENTORY.md`
- Designed failover state machine (`docs/FAILOVER_DESIGN.md`, 12 test cases)
- Built `router/` package: core, state, config, logging, adapters
- Dropped Cerebras (paid) → 5 providers initially, later HF dropped too (paid)

### M3 — AI Router: Failover & Observability
- State persistence (`router/persistence.py`), daily reset scheduler
- Log file output (JSONL), live failover test (4 scenarios)
- Health check workflow (`cloud-router-health.yml`)
- 43 router tests passing

### M4 — Story Analyzer v3.2 Stabilization
- Diagnosed v3.1 over-fit bug: 12 candidates (PAYOFF=1), motor-video-specific phrases
- v3.0 backup had false positives from keywords `baru`/`terima`
- v3.2 fix: union phrases (v3.0 generic + v3.1 specific), moved `terima kasih` to CTA
- Anti over-fit verified with 3 fixtures (cooking, tech-mixed, short vlog)
- 26 harp tests (18 unit + 8 fixture)

### M5 — Full Cloud Migration
- Ported renderer to cloud (`scripts/pipeline/renderer.py`, no burn-in)
- Built AI verifier (`ai_verifier.py`) — batch verify with fallback
- Built full pipeline orchestrator (`full_pipeline.py`)
- Unified workflow `cloud-full-pipeline.yml` (11 steps)
- Local smoke test verified 720x1280 clip output
- **Deleted local legacy** (`ENGINE/` + `autoclip.py`) after verification; archive kept in repo

### M6 — Cloud Orchestration & Termux CLI
- Built `scripts/autoclip_cli.py` (361 lines) — 4 subcommands
- `submit` (rclone upload + GitHub workflow_dispatch)
- `status` (local job store + GitHub runs list)
- `fetch` (rclone download OUTPUT)
- `list` (local jobs view)
- Job store at `~/.autoclip_jobs.json`
- 35 CLI tests; caught & fixed module-identity patch bug (real network call in test → v.mp4 leaked to Drive → cleaned up)

### M7 — End-to-End Testing
- Created 3 fixtures (30s/120s/300s video + matching SRT)
- Real E2E with Groq: short/medium OK, long truncated
- **Bug fix #1:** `max_tokens: 4096` in `openai_compat.py` (Groq truncation)
- **Bug fix #2:** `maxOutputTokens: 4096` + `responseMimeType: json` in `gemini.py`
- **Bug fix #3:** Removed `thinkingConfig.thinkingBudget=0` — caused 400 on gemini-3.5-flash-lite (diagnostic 5-variant test)
- Failover verified live: Groq dead URL → Gemini alive, AI verified
- All 169 tests pass

## Key Decisions

| Decision | Rationale |
|---|---|
| Full cloud strategy | Heavy processing must not run on Termux (rule #4). Local legacy deleted after parity. |
| Drop Cerebras + HF | Both require payment for useful free tier (Cerebras API, HF Inference Providers). Kept Groq/Gemini/OpenRouter. |
| No subtitle burn-in v1 | Simpler pipeline, faster render. Legacy renderer had it — deferred to backlog. |
| Batch AI verify (1 call) | 20 candidates → 1 call (vs 20). Quota-efficient for free tiers. |
| Graceful fallback everywhere | Router fail / parse error / missing keys → heuristic-only result. Pipeline never crashes. |
| Test with real APIs | Mock tests pass but real APIs revealed: token truncation, thinkingConfig 400, model deprecations. |

## Lessons Learned

1. **Test with real APIs, not just mocks** — mocks can't catch token truncation (Groq) or unsupported fields (Gemini thinkingConfig 400)
2. **Graceful fallback saves production** — long fixture parse error → still produced 5 valid clips via heuristic fallback
3. **Model names drift fast** — `llama-3.1-8b-instant` (Groq) deprecated, `gemini-2.0-flash` deprecated, `openrouter/free` replaced specific `:free` models
4. **Module identity in tests** — `patch("pkg.module.fn")` fails when test imports module differently; use `patch.object(mod, "fn")`
5. **Patch isolation matters** — broken patch caused real upload to Drive (v.mp4 leak). Always verify test makes zero network calls.
6. **Diagnostic > guesswork** — 5-variant API test identified `thinkingConfig` as the culprit in one shot

## Known Gaps / Backlog (v1.1+)

- YouTube/TikTok URL support (yt-dlp)
- GitHub Secrets setup for cloud real execution (GROQ/GEMINI/OPENROUTER_API_KEY)
- GITHUB_TOKEN setup for CLI submit (PAT with workflow scope)
- Subtitle burn-in option (port legacy renderer logic)
- Visual scene detector integration (`scripts/harp/analyzer.py`)
- Monitoring & alerting (GitHub Actions notifications, log aggregation)
- Multi-language Story Analyzer rules (currently Indonesian)
- Batch AI verify for >40 candidates (split into 2 calls if needed)

## Final Stats

- **Milestones:** 8 (M1–M8)
- **Tests:** 169 across 4 suites (43 router + 26 harp + 65 pipeline + 35 cli)
- **AI Providers:** 3 live (Groq, Gemini, OpenRouter)
- **Cloud Workflows:** 8 (1 main pipeline + 7 utility/test)
- **Lines of code (core):** router ~800, pipeline ~600, CLI ~360, harp_v3 ~450
- **Bugs found & fixed:** ~10 (with real-API verification)
