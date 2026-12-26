# AUTOCLIP AI Producer Studio — Fase 2

Status: visual intelligence, editing direction, and renderer overlay integration implemented in staging PR.

## Architecture

1. **Media sampling:** FFprobe reads duration; FFmpeg extracts at most six timestamped JPEG frames, resized to a bounded width and size.
2. **Visual intelligence:** Gemini Vision receives sampled frames only, through the existing `GEMINI_API_KEY`. It returns timestamped descriptions, actions, visible objects, and candidate text-safe regions. No key or frame bytes are written to logs or Termux.
3. **Evidence fusion:** nearest visual evidence is attached to HARP candidates only when its timestamp is within the configured distance. AI verification receives transcript and visual evidence separately.
4. **Editing director:** the existing free-provider AI Router generates short on-screen copy, placement, visual direction, and subtitle style for each verified candidate. Output is strict JSON and validated.
5. **Renderer:** FFmpeg burns a bounded text overlay using a temporary text file and a validated placement. Existing subtitles and 720x1280 output are preserved.

## Safety and failure behavior

- Vision is enabled only for the approved full-pipeline workflow via `AUTOCLIP_ENABLE_VISION=true`. The workflow already requires `confirm_processing=true`.
- At most six frames per source are sent to Gemini Vision. Gemini is the only visual provider in this version; there is no paid fallback.
- Missing key, provider quota, invalid model output, or FFmpeg sampling failure returns `visual_analysis_status=unavailable`; it never fabricates visual evidence.
- AI editing directions are advisory data; renderer only consumes validated short text and a fixed allowlist of placements. No arbitrary filter strings, shell commands, or model-supplied FFmpeg options are accepted.
- `execution_authorized=false` and `drive_write_authorized=false` remain the blueprint defaults. The normal full-pipeline workflow still requires explicit processing approval and a separate Drive-upload approval.
- No workflow was dispatched, no source was downloaded, no video was rendered, and no Drive object was written during implementation.

## Current limitations

- Six sampled frames provide scene snapshots, not continuous object tracking or reliable action understanding between samples.
- Text placement uses fixed safe-area coordinates, not per-frame face/object tracking. The visual model may describe text-safe areas, but the current renderer uses a validated placement enum.
- AI directions are generated from HARP-verified clips; no clip is automatically added when HARP/AI verification rejects it.
- A real end-to-end run with Gemini Vision quota and a user-approved source is still needed to validate provider availability and visual accuracy. CI uses mocks and synthetic FFmpeg fixtures.

## Validation

Pipeline Tests include unit coverage for frame sampling, Gemini response validation, visual evidence fusion, editing-direction validation, and overlay filter construction. CI does not consume real provider quota.
