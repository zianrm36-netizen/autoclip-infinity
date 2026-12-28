# Open-source fusion audit — 2026-12-24

## Purpose

Evaluate proven open-source implementations for AUTOCLIP INFINITY without importing entire applications or introducing mandatory paid services. Adapt only component-level patterns that fit the cloud-first architecture, Drive scope restrictions, and current security model.

## Current repository baseline

The `main` branch currently contains:
- Cloud GitHub Actions pipeline for Drive INPUT → transcription → HARP/story analysis → optional AI verification → FFmpeg rendering → Drive OUTPUT.
- Cloudflare Worker Bridge with D1 task persistence and recovery migrations.
- Python AI Router with provider adapters, failover state, persistence, and tests.
- HARP v3 transcript parser/story analyzer and pipeline renderer.
- No complete production web dashboard in the `main` tree. The dashboard work is still represented by open draft PRs on dependent branches.

The mainline pipeline is manually dispatched. The intended product workflow (Drive file selection or authorized URL input, job submission, queue visibility, preview/download) must not be described as live until implemented and end-to-end tested.

## Candidate repository assessment

| Candidate | License / visible activity | Useful component patterns | Decision |
|---|---|---|---|
| [OpenShorts](https://github.com/mutonby/openshorts) | MIT; active repository, substantial adoption | End-to-end clipping product, API/MCP boundaries, speaker-aware reframing, subtitle/render UX | Highest-priority product/UX and media-pipeline reference. Audit individual modules and dependencies before adapting. |
| [AutoClip](https://github.com/artbyjazi/autoclip) | MIT; mature public project, latest visible push older than OpenShorts | Transcript-first highlight selection, speaker tracking, local/remote model abstraction, review/export loop | High-priority reference for candidate selection and clip-review workflow. Local-first assumptions must be removed from any cloud adaptation. |
| [clipyyy](https://github.com/T3-Venture-Labs-Limited/clipyyy) | MIT; newer but small project | Web app + CLI contract, YouTube/file ingest, model-agnostic selection and caption workflow | Useful for UX and interface ideas; not a production architecture authority yet. |
| [YellowBird](https://github.com/yellowbird-labs/YellowBird) | README declares MIT, but repository metadata did not expose an SPDX license; low adoption and README says deployments are down | Redis Streams consumer groups, PostgreSQL task state, distributed FFmpeg workers | Architecture reference only. Do not copy code until license file and operational viability are independently confirmed. |
| [AI Clip Farm](https://github.com/ai-clip-farm/ai-clip-farm) | MIT; low adoption | API hardening, rate limits, structured metrics, retries, retention, container security | Pattern reference only; local-first and Claude-dependent assumptions are not suitable as-is. |
| [Tasque](https://github.com/hackerrahul/Tasque) | License not verified; last visible push is old; README requires Cloudflare paid features | Scheduler/queue patterns over Workers, D1 and Durable Objects | Do not adopt as a dependency. Prefer official Cloudflare Queues/Workflows and current platform docs. |
| [Clipper](https://github.com/jameselle/clipper) | Not yet fully audited | Candidate scoring/rendering patterns | Keep as a secondary research candidate; no code adoption decision yet. |

## Platform architecture guidance

Cloudflare's current guidance distinguishes:
- Queues for buffering and distributing background messages.
- Workflows for multi-step durable processes where step outputs persist and only failed steps need retry.
- A combined design can put a job on a Queue and create a Workflow instance for the longer processing lifecycle.

For AUTOCLIP, this maps to a small authenticated control plane, durable job state, queue dispatch, and a durable per-job workflow. Do not run FFmpeg or Whisper inside a request-serving Worker. Keep media compute on a suitable worker/runtime and use Drive as the explicitly scoped source/output store.

## Integration priorities

1. **Dashboard and control plane**
   - Same-origin authenticated browser session; never expose Bridge shared secrets or lease tokens to browser JavaScript.
   - Drive INPUT listing, explicit source selection, job configuration, submit/cancel controls, live state and progress, output preview/download.
   - No fake metrics or sample jobs in production mode.

2. **Queue and recovery**
   - Idempotency key and unique job identity.
   - Lease fencing, heartbeat renewal, bounded retries only for transient errors, exponential backoff with jitter, dead-letter/terminal state, and crash recovery.
   - Exactly one owner for a lease; stale workers must not overwrite newer task state.
   - Queue messages should contain references/IDs, not large video payloads or secrets.

3. **HARP and selection quality**
   - Preserve transcript evidence and timestamps.
   - Validate finite ordered timestamps, source-duration bounds, maximum clip duration, score ranges, and non-empty evidence.
   - Sequence selection must prefer complete HOOK → ATTENTION → REVEAL → PAYOFF paths over isolated keyword hits.
   - Keep deterministic baseline and AI verification as optional, separately reported stages.
   - Evaluate against a labelled Indonesian/English benchmark; do not claim virality prediction without measured evidence.

4. **Rendering and output quality**
   - Validate source streams with ffprobe before expensive transcription.
   - Add sentence-boundary snapping, audio continuity checks, safe crop/reframe strategy, word-timed captions, and output QC (duration, dimensions, codec, audio stream, non-empty file).
   - Keep renderer deterministic and bounded; never trust candidate-provided paths or filter strings.

5. **Reliability, security and cost**
   - Least-privilege service credentials and Drive root scoping.
   - SSRF-safe URL ingestion; allow only explicitly supported public/authorized source URLs, block private/reserved IPs and redirects to them, cap size/duration, and record source provenance.
   - YouTube ingestion remains disabled until legal/terms, source permissions, downloader security and operational constraints are reviewed.
   - Storage preflight, retention policy, artifact provenance, redacted logs, dependency pinning, and workflow permissions.
   - Avoid paid platform dependencies unless the user explicitly approves them.

## Existing staged work — do not assume merged

As of this audit, the repository has multiple open draft PRs on dependent branches, including:
- #18 Cloud Runner / lease-aware processing foundation
- #19 dashboard shell (explicitly mock/preview only)
- #21 retryable task recovery
- #22 checkpoint provenance
- #23 HARP sequence selection
- #24 checkpoint path safety
- #27 permanent-vs-transient URL failure classification
- #29 dashboard preview contract tests
- #30 Cloudflare Access protected read API
- #31 dashboard read-only live Bridge summary
- #32 HARP deterministic quality gate
- #33 source media preflight

These should be integrated in dependency order with complete tests and a branch ancestry review. Draft PRs are not production capabilities. Do not merge them merely to reduce the PR count.

## Acceptance gates before production

- Unit and contract tests for each module.
- Workflow lint and permissions/security audit.
- End-to-end staging test using synthetic media first.
- Explicit user approval before staging deployment, production deployment, secret/permission changes, migrations, destructive Drive operations, or additional real-video processing.
- Final real-media test must use a user-selected source, unique output job ID, verified Drive quota, and preserve INPUT and existing OUTPUT.

## Sources reviewed

- OpenShorts: https://github.com/mutonby/openshorts
- AutoClip: https://github.com/artbyjazi/autoclip
- clipyyy: https://github.com/T3-Venture-Labs-Limited/clipyyy
- YellowBird: https://github.com/yellowbird-labs/YellowBird
- AI Clip Farm: https://github.com/ai-clip-farm/ai-clip-farm
- Tasque: https://github.com/hackerrahul/Tasque
- Cloudflare Workers best practices: https://github.com/cloudflare/cloudflare-docs/blob/production/src/content/docs/workers/best-practices/workers-best-practices.mdx

---
This document is a research and integration plan, not evidence that external code has been copied or that the dashboard/queue/YouTube workflow is already operational.


## Additional Android chat-shell candidate review — 2026-12-24

### Nusantara Bots (sam666-byte/nusantara-bots)

- License: MIT; repository provides an ARM64 APK and a React Native Android client.
- Useful reusable ideas: chat/agent UI, Chief-to-subagent delegation, server-side runner concepts, approvals, routines, memory, and an MCP client integration surface.
- **Not a zero-cost turnkey solution for AUTOCLIP:** its README explicitly requires the operator to supply an OpenAI-compatible provider endpoint and API key; no model or inference allowance is bundled. Its companion server is a Python 3.11+ process intended to run on a PC, and is required for server-backed bot rooms, memory, MCP, and runner features.
- The repository's server README recommends a private LAN/Tailscale deployment and does not provide a free, always-on public hosting path. Hosting it on a paid VM or paid API is disallowed by this project's cost rule.
- The checked Android Gradle app module delegates minSdkVersion to a shared Gradle property; the exact resolved minimum SDK was not established in this review. Do not claim Android 8.1 compatibility until a reproducible build or APK manifest inspection confirms it. The APK's ARM64 label alone does not prove OS-version compatibility or smooth performance on a 3 GB device.
- Security/architecture caution: the companion server includes broad computer, browser, vault, and file capabilities. AUTOCLIP must not expose those wholesale. If any code is reused, isolate a minimal allowlisted read-only client and keep all credentials server-side.
- Decision: **reference implementation only; do not adopt as the primary app or deploy its companion server at this stage.** Revisit only if a no-card free inference path, compatible remote MCP transport, resolved Android SDK compatibility, and a hardened least-privilege adapter are independently verified.

### Other Android client candidates

- OpenAgent Android (MIT) is local-first and supports user-configured LLM/search/speech/MCP APIs, but still requires external provider endpoints and does not solve free cloud inference or persistent server hosting.
- Agora is a capable BYOK/MCP Android client, but its provider choices likewise do not establish a no-key, no-billing free inference path. Newer versions are GPL-3.0; older versions have a different license, so any reuse requires version-specific license review.
- These clients may inform UI and MCP patterns, but none currently displaces the no-card Cloudflare PWA prototype as the leading low-cost control-surface direction. Cloudflare's free quotas are finite; quota exhaustion must stop cleanly rather than trigger paid fallback.

This review is based on public repository documentation and source configuration. No APK was installed, no external server was run, no provider key was created, and no deployment or account setting was changed.
