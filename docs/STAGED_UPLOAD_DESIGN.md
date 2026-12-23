# Cloud Runner — Staged Upload Design

**Status:** PROPOSAL ONLY — not implemented
**Scope:** Future recovery-safe publication of rendered outputs to Google Drive
**Compatibility requirement:** Preserve the public final path `OUTPUT/<job_id>/PIPELINE`

## Problem

The current runner uploads directly to the final output path. If the process or network stops mid-copy, the final directory can exist with incomplete contents and no valid `_SUCCESS.json`. The runner correctly refuses to reuse or overwrite that ambiguous directory, but an operator must then investigate it manually.

## Proposed lifecycle

Use a unique attempt-specific staging path, separate from the final path:

`OUTPUT/.staging/<job_id>/<task_id-or-attempt-id>/PIPELINE`

1. Validate the task, source identity, local output, and available Drive capacity.
2. Confirm the final path does not exist. Never replace an existing final path.
3. Create a unique staging path for this attempt. If it already exists, stop; never reuse it blindly.
4. Upload local output only to that staging path.
5. Verify exact remote inventory, sizes, MP4 count, and byte checksums against the local output.
6. Build and publish the success manifest inside staging only after all other files pass verification. Read it back and compare it.
7. Promote the verified staging output to the final path only if the storage backend's move operation is proven safe for this exact folder layout.
8. Read back and reconcile the final path. Only then report task success.
9. Retain failed staging data for diagnosis. No automatic cleanup in the first release.

## Critical atomicity caveat

A folder move must not be assumed atomic merely because a CLI command succeeds. Google Drive may implement a move as metadata changes, or the client may fall back to copy-and-delete. A partial promotion could recreate the same ambiguity at the final path.

Before implementation, run isolated experiments against a disposable test folder and establish:

- Whether the configured rclone Google Drive backend supports a server-side folder move for this layout.
- Whether the move preserves every child file and the success marker.
- Whether a reader can observe an incomplete destination during promotion.
- What happens when the move is interrupted or the response is lost.
- Whether source staging remains available after a failed move.
- Whether the final destination is guaranteed not to be overwritten when it appears concurrently.

If these properties cannot be demonstrated, do not use folder promotion. Keep the current fail-closed direct-upload behavior until a safer publication mechanism is designed.

## Idempotency and concurrency

- The task ID plus a fresh attempt identifier must identify one staging directory.
- Never share a staging directory between workers or retries.
- Never overwrite a staging directory that already exists.
- Reconcile a final directory before doing any work; a valid matching final manifest is reusable, while any ambiguity is a hard stop.
- Recheck final-path absence immediately before promotion, but recognize that a check alone does not eliminate races.
- A unique staging path prevents workers from corrupting one another's in-progress upload; it does not by itself make final publication atomic.

## Storage and retention

Staging consumes additional Drive space. Capacity checks must include the full local output size plus a safety margin, without assuming that a move is free or that failed attempts are automatically removed.

Initial implementation must not delete:
- source files under `INPUT`;
- existing final output;
- failed or abandoned staging directories;
- any directory whose ownership or completion state is uncertain.

A later retention policy may propose cleanup of verified, clearly owned stale staging attempts, but that requires separate review and explicit approval before any destructive automation.

## Required tests before enabling

1. Successful upload, exact staging inventory, manifest read-back, promotion, and final reconciliation.
2. Interrupted upload leaves staging only; final path remains absent.
3. Missing or corrupt staging manifest blocks promotion.
4. Unexpected, missing, duplicate, unsafe, or size-mismatched staging entries block promotion.
5. Checksum mismatch blocks promotion.
6. Final path appears before promotion; staging is preserved and final is untouched.
7. Promotion command fails before moving anything; staging remains recoverable.
8. Promotion response is lost after success; runner reconciles final and staging read-only before deciding.
9. Promotion partially succeeds; runner stops and preserves both locations for manual reconciliation.
10. Two workers use distinct attempt paths; neither can overwrite the other's staging data.
11. Insufficient quota prevents staging upload before any remote write.
12. Existing final output is never overwritten, even when its manifest is invalid.

## Rollout gates

- **Gate A — design:** agree on backend semantics and final-path compatibility.
- **Gate B — local simulation:** test lifecycle and failure-state classification without Drive credentials or network writes.
- **Gate C — disposable Drive experiment:** requires explicit user approval; use only a clearly isolated test prefix and disposable data.
- **Gate D — implementation:** add guarded promotion and reconciliation with CI coverage.
- **Gate E — production-like use:** requires separate explicit approval. Do not enable queue processing or deployment as part of this proposal.

Until all gates are passed, the production runner must retain its current direct-upload and fail-closed behavior.
