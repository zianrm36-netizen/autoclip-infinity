# AUTOCLIP AI Supervisor — Phase 25: Provider Intelligence

## Scope
- Detects configured Groq, Gemini, and OpenRouter providers by credential presence only.
- Produces a deterministic, bounded next-provider plan.
- Classifies success, rate limits, authentication/access failures, timeouts, network failures, provider outages, and invalid requests.
- Caps planned provider attempts at three.
- Exposes no credential values and makes no provider API calls.

## Safety
- Provider planning is advisory and does not invoke providers.
- A 429 recommends cooldown and failover; 401/402/403 recommends disabling that provider for the current operation.
- Invalid requests stop rather than blindly retry.
- Execution and Drive-write authority remain false in every classification.
- No video rendering, Bridge queue claim, source mutation, or Google Drive write occurs.

## Validation
Run:
`python -m unittest scripts.test_provider_intelligence -v`

This phase validates planning and classification with deterministic fixtures. It does not claim live provider availability, live quota status, or successful real API failover.
