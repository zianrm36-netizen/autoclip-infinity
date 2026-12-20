# AUTOCLIP INFINITY

Automated video clipping pipeline — cloud-first, Termux-controlled, free-AI only.

**Status:** M1 (Audit & Foundation) — in progress
**Full plan:** [MASTER_PLAN.md](MASTER_PLAN.md)
**Current state:** [PROJECT_STATE.md](PROJECT_STATE.md)

## Architecture

  Termux (control) --> Google Drive (bridge) --> GitHub Actions (heavy)

- Termux = CLI control only (no heavy processing)
- Google Drive = storage bridge (INPUT videos, OUTPUT clips, transcripts)
- GitHub Actions = heavy processing (Whisper, ffmpeg, HARP, rendering)
- AI = free providers only (Groq, Gemini, OpenRouter, HF), automatic failover (M2-M3)

## Directory Structure

  autoclip-infinity/
  ├── .github/workflows/    Cloud workflows (workflow_dispatch only)
  ├── scripts/              HARP parser + Story Analyzer v3.1
  ├── legacy/engine/        Archived local ENGINE (migrated to cloud in M5)
  ├── logs/                 Local logs (gitignored)
  ├── MASTER_PLAN.md        M1-M8 roadmap
  ├── PROJECT_STATE.md      Current milestone + audit findings
  ├── requirements.txt      Termux deps (requests)
  └── requirements-cloud.txt Cloud workflow deps

## Local Data & Drive Layout

Local at /sdcard/AUTOCLIP/ (via ~/storage/shared/AUTOCLIP):
- INPUT/        source videos
- OUTPUT/       processed results
- TRANSCRIPT/   whisper SRT/TXT
- ENGINE/       legacy pipeline (archived in repo, deleted in M5.9)
- TEMP/, ANALYSIS/, PRESET/, SELECTED/

Google Drive at gdrive:AUTOCLIP_INFINITY/:
- INPUT/        source videos + marker files
- OUTPUT/       processed results
- PROCESSING/   empty cloud placeholder
- VALIDATION/   visual validation artifacts (source unresolved)

## Components

| Component | Location | Status | Notes |
|---|---|---|---|
| Cloud Whisper Large-v3-Turbo | .github/workflows/cloud-transcription.yml | WORKING (frozen) | faster-whisper int8 CPU |
| HARP visual (scene detect) | scripts/harp/analyzer.py | WORKING (frozen) | ffmpeg scene detect |
| HARP keyword (SRT heuristic) | legacy/engine/harp_engine_v2.py | ARCHIVED | HOOK/ATTENTION/REVEAL/PAYOFF |
| Story Analyzer v3.1 | scripts/harp_v3/story_analyzer.py | NEEDS FIX (M4) | backup exists |
| SRT parser | scripts/harp_v3/srt_parser.py | PRESENT | helper |
| Cloud clip engine | .github/workflows/cloud-clip-engine.yml | WORKING | 3x30s test clips |
| Cloud drive test | .github/workflows/cloud-drive-test.yml | WORKING | ffprobe report |
| Cloud job worker | .github/workflows/cloud-job.yml | WORKING | generic |
| Cloud test | .github/workflows/cloud-test.yml | WORKING | calls provider_scanner |
| FFmpeg test | .github/workflows/ffmpeg-test.yml | WORKING | sanity |
| AI Router | infinity_core.py (stub) | NOT BUILT (M2-M3) | skeleton only |
| Provider scanner | provider_scanner.py | PRESENT | connectivity check |
| Cloud sync | scripts/autoclip_sync.sh | PRESENT | INPUT up, OUTPUT down |

## Quick Start (Termux)

1. Sync local to Drive INPUT, and Drive OUTPUT to local:
   bash scripts/autoclip_sync.sh
2. Trigger cloud workflow manually (GitHub UI / gh CLI):
   workflows are workflow_dispatch only — no auto-trigger
3. Fetch results back (covered by autoclip_sync.sh on OUTPUT)

Cloud workflows require secret: RCLONE_CONFIG_CONTENT (rclone config for Drive).

## Rules (non-negotiable)

1. No rebuild of working components (Whisper cloud, HARP visual, cloud-clip-engine)
2. Heavy processing = cloud. Termux = control only.
3. Free AI providers only — no paid API
4. One terminal command at a time — wait, analyze, then next
5. No delete / commit / secret changes without explicit approval
6. Update PROJECT_STATE.md after each important step
7. AI Router must auto-failover on quota / rate limit / provider error

## Roadmap

M1 -> M2 -> M3 -> M4 -> M5 -> M6 -> M7 -> M8. Full detail: MASTER_PLAN.md

- M1  Audit & Foundation (current)
- M2  AI Router — Design & Skeleton
- M3  AI Router — Failover & Observability
- M4  Story Analyzer v3.1 Stabilization
- M5  Full Cloud Migration (port all local ENGINE logic, then delete local)
- M6  Cloud Orchestration & Termux Control (CLI submit/status/fetch)
- M7  End-to-End Testing
- M8  Production Hardening & Handoff

## Known Gaps

- VALIDATION/ on Drive has no generator in repo/local (unresolved)
- AI Router not built yet (M2)
- Story Analyzer v3.1 needs fix (M4)
- Pipeline not chained end-to-end (M5)
- TRANSCRIBE-RESTORASI-002 output not yet fetched to local

## Out of Scope (intentional)

- autoclip.pypython autoclip.py (typo duplicate in /sdcard, ignored)
- ENGINE/INFINITY/ mirror (already tracked at repo root)
- __pycache__/, *.pyc, *.log, .env* (gitignored)
