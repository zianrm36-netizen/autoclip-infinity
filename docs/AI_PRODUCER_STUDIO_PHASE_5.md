# AUTOCLIP AI Producer Studio — Phase 5: Adaptive Quality Control

Status: implementation in review on `feat/phase-5-adaptive-quality-control`.

## Quality-control pipeline

1. **Deterministic media integrity:** each successful render is independently inspected with FFprobe for H.264, exact 720x1280 portrait dimensions, 23.5–60 fps, expected duration, and AAC audio presence. FFmpeg performs a strict full decode (`-xerror`) to detect corrupt/truncated media.
2. **Rendered-frame visual review:** when enabled by the cloud workflow, Gemini Vision samples two frames per rendered clip. The review is bounded to the renderer's maximum of five clips; it does not claim continuous motion or frame-by-frame tracking.
3. **Evidence-led AI assessment:** the existing AI Router evaluates sampled visual descriptions alongside HARP v4 Hook/Attention/Reveal/Payoff evidence, campaign strategy, and timed editing directions. It scores campaign alignment, story coherence, text/evidence alignment, and sampled visual alignment.
4. **Fail-closed outcomes:** a clip passes only when technical checks pass, rendered visual review is available, the AI response is complete and valid, all four quality flags are true, and the score is at least 7/10. Unavailable/ambiguous AI evidence becomes `review`; technical corruption or an explicit AI rejection becomes `rejected`.
5. **Drive publication gate:** the existing upload eligibility check now requires overall quality status `passed` and an explicit pass for every rendered clip. Review/rejected results remain available in the Actions artifact and cannot be uploaded as finished output.

## Safety invariants

- HARP v4 remains the authority for eligibility and source timestamps. Quality Control cannot create candidates, alter boundaries, or trim the Payoff.
- Quality Control is read-only: it never edits a rendered clip, re-renders, retries, claims a queue task, or authorizes execution/Drive writes.
- The AI review is advisory and evidence-bounded; it cannot override deterministic media failures.
- Existing free-provider AI Router and Gemini Vision configuration only. No new provider, key, paid plan, billing, or secret.
- The workflow's existing `confirm_processing=true` and separate `confirm_drive_upload=true` approvals remain required. Upload additionally requires QC pass.
- QC report is written to `quality_control.json` and embedded in `pipeline_report.json` before the artifact is saved.

## Validation boundary

CI uses synthetic MP4/FFprobe/FFmpeg fixtures and mocked AI responses. It validates codec, resolution, duration, full-decode, missing-audio review, missing visual evidence, malformed AI output, explicit rejection, and Drive gating. It does not consume live provider quota or process the user's real source. Two sampled frames per clip are snapshots only; they cannot verify continuous motion, every subtitle frame, or fine-grained typography. A user-approved real processing run is required for live visual quality validation.
