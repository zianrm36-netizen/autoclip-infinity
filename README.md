# AUTOCLIP INFINITY

Automated video clipping pipeline — cloud-operated, free-AI only. Termux is optional remote-terminal tooling, not a video-processing runtime.

**Release baseline:** v1.0.0 (historical).
**Current staging status (2026-12-25):** PRs [#34](https://github.com/zianrm36-netizen/autoclip-infinity/pull/34), [#43](https://github.com/zianrm36-netizen/autoclip-infinity/pull/43), [#64](https://github.com/zianrm36-netizen/autoclip-infinity/pull/64), [#66](https://github.com/zianrm36-netizen/autoclip-infinity/pull/66), and [#67](https://github.com/zianrm36-netizen/autoclip-infinity/pull/67) are merged into `cloud-agent-integration-staging`. PR #66 adds the safe Termux-to-existing-Codespace bootstrap; PR #67 adds the one-link setup guide. PR #64 keeps staging Bridge deployment manual-only and branch-guarded. **Production readiness is not claimed.**
**Current staging addendum:** [docs/STAGING_STATUS_2026-12-25.md](docs/STAGING_STATUS_2026-12-25.md).
**Historical state and validation log:** [PROJECT_STATE.md](PROJECT_STATE.md).
**Full plan:** [MASTER_PLAN.md](MASTER_PLAN.md) · **Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md) · **Runbook:** [RUNBOOK.md](RUNBOOK.md).
**One-link Termux guide:** [docs/TERMUX_ONE_LINK_GUIDE.md](docs/TERMUX_ONE_LINK_GUIDE.md).

A documentation-only commit without checks must not be described as CI-verified. Use exact commit/check evidence when reporting validation.

## What It Does

Upload a source video to Google Drive `AUTOCLIP_INFINITY/INPUT/`, then start **AUTOCLIP INFINITY FULL PIPELINE** from GitHub Actions. GitHub Actions performs transcription, HARP/story analysis, AI verification, rendering, and stores approved results.

## Quick Start — Cloud

1. Upload the source video to Google Drive `AUTOCLIP_INFINITY/INPUT/`.
2. Open the repository's **Actions → AUTOCLIP INFINITY FULL PIPELINE**.
3. Choose **Run workflow**, enter the exact source filename and a unique job ID.
4. Set `confirm_processing=true` only when approving processing of that real source.
5. Set `confirm_drive_upload=true` only when separately approving output writes to Drive.
6. Inspect the final workflow conclusion, report, and artifact/output. A started workflow is not proof of success.

Processing and Drive upload are separate approvals. The workflow checks the source, refuses an existing output job directory, and checks available Drive space before upload.

## Optional Termux Remote Terminal

See the [one-link Termux guide](docs/TERMUX_ONE_LINK_GUIDE.md). The pinned installer installs/checks GitHub CLI, OpenSSH, and Git, then creates an `autoclip` command that SSH-connects to an **existing** Codespace for this repository.

- The GitHub account on the phone must have access to this repository and authorize the `codespace` scope.
- The installer does not create or start Codespaces; that remains a manual, quota-aware choice.
- It does not install local Python, FFmpeg, or rclone; it does not process videos, run background sync, deploy Cloudflare resources, or write to Drive.
- The guide is a normal webpage with copyable commands, not a one-click Android command runner.

Codespaces usage may consume GitHub quota. Check the usage shown by GitHub before creating or starting a Codespace.

## Optional Local CLI

`scripts/autoclip_cli.py` remains optional for supported computers. It is not required for the standard GitHub Actions cloud workflow.

## Prerequisites

**GitHub Actions:** repository access and permission to run workflows. `RCLONE_CONFIG_CONTENT` is required for Drive access. AI provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`) are optional; heuristic-only fallback may be used when unavailable.

**Source storage:** the selected source must already exist in the configured Drive `AUTOCLIP_INFINITY/INPUT/` folder.

## Architecture

    GitHub Actions trigger
             |
             v
    Google Drive INPUT ---> GitHub Actions cloud pipeline
                                   |
                       Whisper + HARP + AI verify
                                   |
                              FFmpeg render
                                   |
                                   v
                    Approved Drive OUTPUT / Actions artifact

## Repository Map

- `.github/workflows/` — cloud pipeline, CI, diagnostics, and guarded staging automation.
- `router/` — AI Router, failover, circuit breaker, and tests.
- `scripts/pipeline/` — cloud pipeline, verifier, and renderer.
- `scripts/harp_v3/` — Story Analyzer and fixtures.
- `scripts/termux/install.sh` — optional remote Codespaces bootstrap.
- `docs/TERMUX_ONE_LINK_GUIDE.md` — fresh-phone setup and troubleshooting.
- `docs/STAGING_STATUS_2026-12-25.md` — current integration addendum.
- `PROJECT_STATE.md` — historical status and validation log.
- `MASTER_PLAN.md` — full roadmap.
- `ARCHITECTURE.md` / `RUNBOOK.md` — architecture and operations.

## Safety Rules

1. Heavy processing and normal pipeline operation run in the cloud. Termux is optional SSH control only.
2. Free AI providers only; no paid API.
3. No delete, deployment, secret, permission, or production changes without explicit approval.
4. Preserve source and final output files; no automatic cleanup or overwrite.
5. Never share tokens, passwords, OTPs, or private SSH keys in chat.
6. Do not deploy Worker/D1, claim queue tasks, process real videos, or write to Drive without explicit approval for that exact operation.

## Roadmap and Known Gaps

See [MASTER_PLAN.md](MASTER_PLAN.md) for the detailed roadmap, [PROJECT_STATE.md](PROJECT_STATE.md) for historical validation records, and the [staging status addendum](docs/STAGING_STATUS_2026-12-25.md) for the latest Termux/bootstrap integration notes.

Production deployment, staging Worker/D1 migration, Cloudflare Access routing, and full real-world end-to-end readiness are not claimed by this documentation update.

## License and Credits

Personal project; no external license declared. Uses Whisper/faster-whisper, free AI provider tiers, FFmpeg, rclone, and GitHub Actions.
