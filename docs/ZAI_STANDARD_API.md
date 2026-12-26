# Z.AI Standard API Provider

AUTOCLIP INFINITY supports Z.AI Standard API as an optional fourth AI Router provider.

## Configuration

- GitHub Actions secret: `ZAI_API_KEY`
- Optional model override: `ZAI_MODEL`
- Default model: `glm-4.7`
- Standard API base URL: `https://api.z.ai/api/paas/v4`
- Chat completions endpoint: `/chat/completions`
- Authentication: HTTP Bearer token

The adapter is OpenAI-compatible and uses the shared bounded HTTP adapter. The API key is read only from the process environment and is never written to source files or logs.

## Routing and cost controls

- Provider order: Groq, Gemini, OpenRouter, then Z.AI.
- Z.AI is included only when `ZAI_API_KEY` is present.
- The router has a hard maximum of four provider calls per individual `route_call`.
- AI Producer Chat and the full pipeline use one attempt per provider, so retries cannot consume the budget before Z.AI is reached.
- Standard API usage may be billable. Check the Z.AI account balance, usage bundle, and pay-as-you-go settings before adding the secret.

Adding the secret enables Z.AI as a fallback; it does not itself authorize video rendering, Google Drive uploads, queue execution, or deployment.

## Validation

Automated tests mock HTTP responses. They validate endpoint construction, model selection, response parsing, authentication failures, rate limits, timeouts, network errors, and reachability of the fourth provider without sending a live request to Z.AI.
