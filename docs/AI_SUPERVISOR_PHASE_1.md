# AUTOCLIP AI Supervisor — Phase 1

## Purpose
The AI Supervisor is an advisory and recovery-planning layer for pipeline jobs.
It combines deterministic safety policy with optional natural-language advice
from the existing AI Router (Groq → Gemini → OpenRouter).

## Phase 1 scope
- Classifies successful, transient, rate-limited, fatal, and unknown stage outcomes.
- Recommends continue, bounded retry, checkpoint resume, bounded quota wait, or stop.
- Uses the existing free-provider router only for a short explanation and operator advice.
- Falls back to local explanations when all providers are unavailable.
- Treats provider output as untrusted advice; it cannot change the deterministic action.

## Safety invariants
- No shell execution or arbitrary tool invocation.
- No Bridge queue claim, lease mutation, rendering, source deletion, or Google Drive write.
- No processing or upload consent is created or inferred.
- Retry counters are bounded; quota waits are capped at 300 seconds.
- Unknown and non-retryable states fail closed.
- Every result explicitly reports execution_authorized=false and drive_write_authorized=false.

## Not yet implemented
This phase does not yet run as a background monitor or automatically resume a workflow.
The next phase will integrate structured supervisor reports into GitHub Actions job
summaries and checkpoint-aware retry orchestration, with tests for timeout and
provider failure scenarios.
