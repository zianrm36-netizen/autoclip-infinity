# AUTOCLIP INFINITY — MASTER PLAN

> **Current operating rule (2026-12-23): cloud-only.** This file preserves the original v3 roadmap as historical project history. Its older Termux-control milestones, local setup steps, and device commands are superseded. Normal operation must use GitHub Actions + Google Drive and must not require Termux, Android shell, local Python/rclone, or a phone-side agent. Optional CLI code may remain for supported computers only.

**Version:** v3 (approved 2026-12-20) — full cloud strategy
**Status:** HISTORICAL ROADMAP — operating rules superseded by the cloud-only clarification above

## Overview
Automated video clipping pipeline.
- Heavy processing: cloud (GitHub Actions)
- Control: GitHub Actions (cloud workflow UI)
- AI: free providers only, automatic failover
- Storage: Google Drive (gdrive:AUTOCLIP_INFINITY/{INPUT,OUTPUT})
- Strategy: FULL CLOUD pipeline. Phone-side Termux is not part of the supported operating model. Legacy local ENGINE migration notes below are historical.

## Rules (non-negotiable)
1. No rebuild of working components (Whisper cloud, HARP parser)
2. Heavy processing and normal operation = cloud; no phone-side Termux dependency
3. Free AI providers only — no paid API
4. One terminal command at a time — wait, analyze, then next
5. No delete / commit / secret changes without explicit approval
6. Update PROJECT_STATE.md after each important step
7. AI Router must auto-failover on quota / rate limit / provider error

## Milestones

### M1 — Audit & Foundation
Goal: Infra mapping + base docs + safe backup.
- M1.1 Audit repo, workflows, root files + backup checkpoint — DONE 2026-12-20
- M1.2 Audit Termux env + Drive connectivity — DONE 2026-12-20
- M1.3 Audit Google Drive structure — DONE 2026-12-20
- M1.3b Audit local ENGINE pipeline (7 scripts, 2 HARP systems) — DONE 2026-12-20
- M1.3c Backup archive: copy ENGINE/*.py + autoclip.py to repo legacy/engine/ — NEXT
- M1.4 Docs: requirements.txt + README.md + review .gitignore
- M1.5 Close M1: finalize PROJECT_STATE.md, merge checkpoint/m1-audit -> main
Done: env & Drive verified, local archive preserved, docs present, backup merged.

### M2 — AI Router: Design & Skeleton
Goal: Build router foundation with failover-ready architecture.
- M2.1 Provider inventory: research free AI providers (Groq, Gemini free tier, OpenRouter free) + register accounts. Document limits, models, latency, key requirements.
- M2.2 Design failover state machine (quota -> switch, rate limit -> backoff + switch, 5xx -> switch, 4xx -> log + skip)
- M2.3 Router core (refactor infinity_core.py or new router.py module)
- M2.4 Provider adapters (3 providers: groq, gemini, openrouter; unified interface)
- M2.5 Config & secrets (GitHub Secrets for cloud, .env for Termux local)
Done: 2+ provider adapters, failover logic tested in simulation, secure key management.

### M3 — AI Router: Failover & Observability
Goal: Automatic failover running + observable.
- M3.1 Quota tracking (per-provider counter, daily/monthly reset)
- M3.2 Rate-limit detection (parse 429 + Retry-After)
- M3.3 Automatic failover chain (primary -> fallback -> fallback2)
- M3.4 Retry with exponential backoff
- M3.5 Structured logging (JSON): provider, latency, status, fallback reason
- M3.6 Health check workflow in GitHub Actions
Done: Simulated quota/rate limit/provider down -> auto-switch without crash.

### M4 — Story Analyzer v3.1 Stabilization
Goal: Fix the component noted as needing repair.
- M4.1 Repro & bug documentation: run story_analyzer.py with sample SRT, capture input/output/errors
- M4.2 Compare with story_analyzer_v3_backup.py — find regression/deltas
- M4.3 Fix logic + guard rails
- M4.4 Test with multiple SRT fixtures (short, long, mixed language)
- M4.5 Update state + commit to branch
Done: Story Analyzer consistent on all fixtures, no crashes, valid output.

### M5 — Full Cloud Migration
Goal: Migrate ALL local pipeline logic to cloud workflows. Termux = control only.
- M5.1 Port clean_subtitle.py -> cloud workflow step
- M5.2 Port split_subtitle.py -> cloud workflow step
- M5.3 Port harp_engine_v2.py (keyword HARP: HOOK/ATTENTION/REVEAL/PAYOFF) -> cloud
- M5.4 Port scripts/harp/analyzer.py (visual HARP, scene detect) -> cloud
- M5.5 Port renderer_v2.py (ffmpeg clip renderer) -> cloud
- M5.6 Chain: Whisper SRT -> clean -> split -> HARP -> Story Analyzer -> AI Router -> renderer -> Drive OUTPUT
- M5.7 Smoke test full pipeline with 1 sample video
- M5.8 Verify cloud output parity vs local legacy
- M5.9 DELETE local legacy (ENGINE/*.py, autoclip.py + dupe, ENGINE/INFINITY) — ONLY after M5.8 proven
  - KEEP: scripts/autoclip_sync.sh (Termux control), output artifacts
Done: Full cloud pipeline proven, local legacy deleted, Termux = control only.

### M6 — Cloud Orchestration & Termux Control
Goal: Termux = clean remote control, cloud = executor.
- M6.1 Submission format: put file in INPUT/ — either video file, text file with online URL, or Google Drive shared link
  - Online URL (YouTube/TikTok/etc): needs yt-dlp in cloud
  - Google Drive shared link: needs URL parsing + rclone
- M6.2 Workflow parser: read INPUT/, detect video file vs link text
- M6.3 CLI Termux: autoclip submit — sync to Drive + trigger workflow
- M6.4 CLI Termux: autoclip status <job_id> — poll GitHub API
- M6.5 CLI Termux: autoclip fetch <job_id> — download OUTPUT
- M6.6 Update autoclip_sync.sh for new workflow
Done: From Termux, one submit command -> monitor -> fetch result. No manual GitHub access.

### M7 — End-to-End Testing
Goal: Prove full pipeline robustness.
- M7.1 Fixture videos (short, medium, long, multi-language)
- M7.2 Full pipeline test: video -> complete output
- M7.3 Failover simulation: kill 1 provider -> pipeline continues
- M7.4 Regression suite
- M7.5 Stress test (quota/size/timeout)
Done: All tests pass, pipeline handles 3+ different videos autonomously.

### M8 — Production Hardening & Handoff
Goal: Long-term operational readiness.
- M8.1 Final docs: README + ARCHITECTURE.md + RUNBOOK
- M8.2 Monitoring & alerting
- M8.3 Backup strategy
- M8.4 Release tag v1.0 + PR merge to main
- M8.5 Post-mortem + next iteration backlog
Done: v1.0 released, docs complete, runbook clear, ready for routine use.

## Dependency Chain
M1 -> M2 -> M3 -> M4 -> M5 -> M6 -> M7 -> M8

## Frozen Components
- .github/workflows/cloud-transcription.yml (Whisper Large-v3-Turbo)
- scripts/harp/analyzer.py (HARP parser)
- RCLONE_CONFIG_CONTENT secret
