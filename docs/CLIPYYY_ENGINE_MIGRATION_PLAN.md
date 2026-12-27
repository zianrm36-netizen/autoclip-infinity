# Clipyyy Engine Migration Plan

**Status:** approved for staging evaluation; not production-ready.
**Target branch:** `cloud-agent-integration-staging`
**Working branch:** `feat/clipyyy-engine-migration`
**Upstream:** https://github.com/T3-Venture-Labs-Limited/clipyyy
**Upstream license:** MIT (retain copyright and license notices when adapting or vendoring code).

## Decision

Use Clipyyy as the reference/foundation for the media-clipping execution path, but do not blindly copy its entire application or replace AUTOCLIP's existing editorial and safety controls. Integrate in small, reviewable stages and keep the existing pipeline available until the new path passes real-video acceptance tests.

## What to reuse or adapt

- Word-level transcription timestamps from faster-whisper, with the existing AUTOCLIP Whisper Large-v3-Turbo configuration and language handling retained where practical.
- Sentence-boundary-aware clip selection and timestamp validation.
- Resumable stage-oriented execution and explicit stage artifacts.
- Optional face-aware reframing, only when dependency/runtime checks pass; safe full-frame/padded fallback otherwise.
- Caption generation/rendering patterns and FFmpeg output validation.
- CLI-friendly JSON reports for automation and future Termux/Codespaces control.

## What must remain AUTOCLIP-owned

- HARP editorial policy: every chosen clip must have a compelling Hook, sustained Attention, a Reveal, and a complete Payoff. A clip may contain a locally complete mini-arc; it must not invent a verdict or depend on context outside the clip.
- Existing AI Router and approved free-first providers (Groq, Gemini, Z.AI). Do not introduce a mandatory OpenRouter dependency or send transcript data to an unapproved provider.
- Campaign Intelligence, visual intelligence, editorial verification, editing direction, stage cache integrity, and adaptive post-render QC unless a measured migration proves a component is superior.
- Source provenance, one-file/one-job safeguards, retry limits, immutable input handling, and separate Drive upload consent.
- Cloud-first GitHub Actions/Codespaces execution. No requirement for Termux-local Python, a public web dashboard, Cloudflare, or paid infrastructure.

## Explicitly excluded unless separately approved

- OpenRouter-only LLM configuration as a required path (upstream currently configures OpenRouter as its LLM provider).
- Pexels B-roll API, Buffer publishing/auto-posting, and external upload destinations.
- Exposing Clipyyy's unauthenticated local web app to the network.
- Any production deployment, automatic Drive OUTPUT writes, or billing-enabled provider.

## Staged implementation

1. **Compatibility and dependency audit** — map Clipyyy modules to AUTOCLIP interfaces; pin compatible versions; identify heavyweight/optional dependencies and supply CPU-safe fallbacks.
2. **Engine adapter** — add an AUTOCLIP-owned adapter that accepts an existing local video and transcript, maps validated HARP candidates into the Clipyyy-compatible render/reframe interfaces, and writes a deterministic JSON manifest. No new provider or network dependency in this stage.
3. **Transcription adapter** — evaluate word-level faster-whisper timestamps against current Whisper output; keep the current large-v3-turbo cloud configuration unless runtime, cost, and quality tests justify a change.
4. **HARP selection integration** — retain AUTOCLIP AI Router and editorial verifier; enforce exactly the requested clip count only when enough candidates pass quality checks. Never fabricate clips to fill a quota.
5. **Render and QC integration** — generate vertical MP4s with captions, probe every output, decode-check media, verify duration/aspect/audio/subtitles, and reject incomplete or corrupt files.
6. **Real-source acceptance test** — process a non-trivial Indonesian source video and verify all three requested clips, HARP evidence, timestamps, rendered files, and QC reports.
7. **Cutover decision** — only after acceptance passes, make the new engine the staging default. Keep rollback to the previous renderer. Production/main remains untouched until separately authorized.

## Acceptance criteria

- No mandatory paid service, credit card, or OpenRouter key.
- No source deletion, move, or overwrite.
- No Drive OUTPUT upload without the separate explicit approval input.
- Three clips requested means up to three valid clips; fewer is an honest quality outcome, not a fabricated success.
- Each clip is independently understandable and has timestamped HARP evidence.
- Every delivered MP4 exists, is non-empty, decodes, contains a video stream, and passes FFprobe checks.
- CI tests cover adapter contracts, invalid timestamps, missing audio, failed renders, retries, and consent boundaries.
- All work remains on staging until explicitly approved for wider rollout.

## Upstream technical constraints observed

The upstream README and source currently require Python 3.11–3.12 and include faster-whisper, FastAPI, httpx, MediaPipe, ONNX Runtime, yt-dlp, and other dependencies. Its LLM adapter currently exposes OpenRouter as its provider. Its pipeline has download, transcribe, select, plan, B-roll, reframe, and render stages. These are useful patterns, but they are not a drop-in replacement for AUTOCLIP's existing workflow and provider policy.
