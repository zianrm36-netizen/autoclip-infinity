# AI Editorial Engine — HARP Retired from the Active Pipeline

## Decision

The standalone HARP candidate generator is no longer the active editorial decision-maker. Its v4 standards are retained as the AI Producer's editorial policy. AI Producer owns semantic understanding, candidate discovery, stage selection, and editorial scoring.

This is an architecture migration, not a quality downgrade.

## Runtime order

1. Whisper supplies timestamped transcript segments.
2. Visual Intelligence samples a bounded number of frames when explicitly enabled. Unavailable visual evidence is reported as unavailable; it is never fabricated.
3. Campaign Intelligence classifies the source from transcript and visual evidence before clip discovery.
4. AI Editorial Intelligence reads the source context and proposes up to five candidates. It can choose a complete Hook/Attention/Reveal/Payoff story, a standalone emotional/funny/reaction moment, or no candidates. It must not force a clip from weak evidence or invent missing story stages.
5. AI Verifier independently checks the discovered candidate evidence.
6. Editing Director creates stage-specific text, placement, subtitle style, and visual direction without changing timestamps.
7. FFmpeg Renderer renders the approved candidate blueprint.
8. Adaptive Quality Control performs deterministic media validation and a bounded post-render AI/visual review.

The former early return after a zero-result lexical HARP scan is removed. Visual and campaign intelligence now run before candidate discovery, so the AI is not prevented from understanding a video merely because a keyword heuristic found no candidate.

## Editorial policy embedded in AI

The AI is instructed to evaluate Hook, Attention, Reveal, and Payoff as distinct story beats:

- Hook: begins the clip; strongest opening, no more than three seconds.
- Attention: sustains curiosity and avoids a dead gap longer than two seconds.
- Reveal: normally appears at 40–75% of the clip.
- Payoff: fulfills the Hook and retains at least 0.5 seconds of breathing room.
- Clip duration: 25–60 seconds.
- Stage scores: each stage is scored separately from 0–10; no stage below 6.
- Weighted score: Hook 35%, Payoff 30%, Reveal 20%, Attention 15%; a loop bonus is allowed only when the ending genuinely connects to the opening.
- The AI must preserve sentence/context boundaries and must not truncate a payoff to satisfy duration.

A standalone moment is allowed only when the source contains a self-contained emotional/funny/reaction beat with a grounded opening segment; it does not have to pretend to contain Reveal and Payoff. These are AI editorial standards, not a second candidate-generation engine. The deterministic parser only validates model output and safety boundaries.

## Deterministic safeguards

- Candidate timestamps must be finite, ordered, within the source, and compatible with stage order.
- Hook must begin at the clip start and fit within three seconds.
- Reveal placement and clip duration must satisfy the policy.
- Hook/Payoff must retain sentence-boundary evidence.
- Stage text must be verbatim-grounded in the supplied transcript.
- Attention transcript cues are checked for gaps over two seconds as a conservative subtitle-timestamp proxy.
- Payoff must retain at least 0.5 seconds before the clip end.
- Invalid candidates are rejected with a reason; there is no lexical or heuristic fallback when AI is unavailable.
- AI discovery and verification cannot authorize execution or Drive publication.

The parser does not claim that subtitle timestamps are a perfect silence detector. Audio waveform analysis remains a separate future capability.

## Technical quality remains deterministic

HARP removal does not remove FFprobe/FFmpeg safeguards. Rendered files still require valid H.264, exact 720x1280 output, supported frame rate, duration consistency, AAC audio, and full decode. Missing or ambiguous AI/visual evidence remains REVIEW, not an automatic pass.

## Authorization boundaries

- Existing confirm_processing=true remains required for source processing.
- Existing confirm_drive_upload=true remains a separate requirement for Drive publication.
- AI Editorial, Campaign Intelligence, Editing Director, and QC remain advisory/validation components; none can authorize a render, queue claim, deployment, or Drive write.
- No user video is rendered and no Drive file is written by this migration's CI tests.

## Compatibility

Legacy HARP checkpoint parameters remain accepted by the pipeline entrypoint to avoid breaking existing callers, but they are ignored and never restored. The old HARP analyzer and its standalone tests remain in the repository as historical/reference code; they are not imported by the active full pipeline.

## Validation

Synthetic regression tests cover candidate parsing, exact transcript grounding, invalid timing, Hook/Payoff thresholds, Reveal placement, attention gaps, payoff breathing room, provider failure, no-router behavior, AI Editorial-to-Director integration, and a real FFmpeg synthetic render/QC integration. CI results are recorded in the pull request; these tests do not establish real-source creative quality or production readiness.
