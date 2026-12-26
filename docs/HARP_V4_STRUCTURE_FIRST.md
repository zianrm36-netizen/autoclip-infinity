# HARP v4.0 — Structure-first clipping

HARP v4 replaces total-score-first ranking with explicit story structure. Every assessed candidate is retained with a decision and rejection reason.

## HARP candidate

A normal HARP clip contains four independently scored segments:

- **Hook:** the clip begins at the exact start of the strongest hook sentence. The hook cue must be no longer than 3 seconds and end at a sentence boundary.
- **Attention:** transcript material between hook and reveal. It must contain a curiosity/conflict/open-loop signal and subtitle timestamp gaps may not exceed 2 seconds.
- **Reveal:** must begin between 40% and 75% of final clip duration.
- **Payoff:** must be complete at a sentence boundary. The output end is always payoff end + 0.5 seconds; HARP never shortens the payoff to fit the 60-second ceiling.

Final HARP duration is 25–60 seconds. If a candidate exceeds 60 seconds, it is rejected intact. A later detected hook is evaluated as a separate candidate, which may produce a shorter clip without cutting the payoff. If no later hook can satisfy the duration, the original candidate is rejected intact. If reveal is too early or too late, the candidate is explicitly rejected; later reveal anchors may be evaluated using the intervening original transcript as attention.

## Scoring

Each stage receives an independent 0–10 score. The combined score is:

`hook × 0.35 + payoff × 0.30 + reveal × 0.20 + attention × 0.15`

A hook/payoff loop adds 0.5, capped at 10; the current loop detector uses meaningful-token overlap as a deterministic proxy. Hook below 6 or payoff below 6 always rejects a normal HARP candidate regardless of combined score.

## Standalone moments

Spontaneous funny, emotional, or reaction moments are emitted as `tipe: "moment"` when no plausible reveal follows. They are not forced to invent a reveal or payoff. Moment scoring uses only hook and emotion; the hook/emotion mean determines the moment score. The compatibility `category` field remains `HOOK` so the existing verifier can still consume it; `tipe` is the authoritative HARP/moment distinction. The same 25–60 second output-duration gate applies; the clip starts at the moment sentence and extends only to a later sentence boundary in the source.

## JSON and audit trail

Every candidate contains `tipe`, `start`, `end`, `segmen`, `skor_harp`, `loop`, and `alasan_gugur`. HARP candidates also retain backward-compatible timestamp/evidence fields for the existing verifier and renderer. Rejected candidates remain in `rejected_candidates` with the full candidate payload and reason; quality-gate rejections are copied into `alasan_gugur`.

## Measurement limits

HARP v4 currently scores transcript evidence deterministically. The 2-second ATTENTION continuity check uses gaps between SRT cue timestamps as a proxy; it does **not** measure waveform silence inside a cue. Sentence boundaries are approximated from SRT cue ends and punctuation. Visual/audio semantic judgment is not claimed. The downstream render QC remains responsible for validating the actual output.
