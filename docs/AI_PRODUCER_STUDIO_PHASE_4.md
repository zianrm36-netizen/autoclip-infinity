# AUTOCLIP AI Producer Studio — Phase 4: Adaptive Editing Director

Status: complete and merged through [PR #128](https://github.com/zianrm36-netizen/autoclip-infinity/pull/128) to `cloud-agent-integration-staging`.

## What changed

1. **HARP-stage-aware direction:** the Director receives the validated HARP v4 stages separately: Hook, Attention, Reveal, and Payoff. Standalone `moment` candidates receive only a moment direction; they are not forced into a four-stage story.
2. **Campaign-aware creative treatment:** the campaign brief is optional context. It may influence the creative angle, but it cannot override HARP eligibility or source evidence.
3. **Visual-safe placement:** bounded visual descriptions and detected text-safe regions are provided as context. The model selects only from a fixed placement allowlist.
4. **Timed overlay plan:** the model cannot return timestamps. The system derives each overlay's start from the corresponding HARP stage and caps its display window at 2.5 seconds.
5. **Subtitle presets:** the Director chooses one of four renderer-owned presets: `default`, `bold`, `clean`, or `compact`.
6. **Renderer integration:** FFmpeg receives file-backed text overlays with an enable interval relative to the clip. Existing 720x1280 output, subtitles, audio, and quality checks remain in place.

## Safety invariants

- HARP v4 remains the sole authority for candidate eligibility and clip boundaries.
- The Director cannot create candidates, edit timestamps, extend/shorten clips, trim the payoff, or change the 0.5-second payoff breath.
- Model output is strict-JSON validated. Unknown stages, missing stages, duplicate indexes, unsupported placements/styles, and oversized text fail closed.
- Overlay timing is computed only from HARP stage timestamps; model-supplied time fields are ignored.
- Text is written to temporary files and cleaned after rendering. FFmpeg filter fragments and arbitrary commands are never accepted from the model.
- Existing processing and Drive upload approvals are unchanged. No render, upload, queue claim, or deployment is performed by Phase 4 CI.
- Existing free-provider AI Router only; no new API keys, paid provider, billing, or secrets.

## Validation boundary

Unit and synthetic renderer tests validate HARP stage mapping, moment handling, timestamp immutability, stage-window filters, subtitle presets, clip-selection alignment, and temporary-file cleanup. PR Pipeline Tests [#51979945176](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/51979945176) and post-merge Pipeline Tests [#51980061443](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/51980061443) passed. The synthetic FFmpeg smoke test exercises a real timed drawtext render. CI does not use a real user video or consume live provider quota. A separately approved real processing run is still required to evaluate actual visual placement and creative quality.
