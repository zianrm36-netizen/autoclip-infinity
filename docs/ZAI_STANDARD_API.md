# Z.AI Standard API Provider

AUTOCLIP INFINITY supports Z.AI Standard API as an optional fourth AI Router provider.

## Configuration

- GitHub Actions secret: `ZAI_API_KEY`
- Optional model override: `ZAI_MODEL`
- Default model: `glm-5.3-flash`
- Standard API base URL: `https://api.z.ai/api/paas/v4`
- Chat completions endpoint: `/chat/completions`
- Authentication: HTTP Bearer token

The adapter is OpenAI-compatible and uses the shared bounded HTTP adapter. The API key is read only from the process environment and is never written to source files or logs.

## Routing and cost controls

- Provider order: Groq, Gemini, OpenRouter, then Z.AI.
- Z.AI is included only when `ZAI_API_KEY` is present.
- The router has a hard maximum of four provider calls per individual `route_call`.
- AI Producer Chat and the full pipeline use one attempt per provider, so retries cannot consume the budget before Z.AI is reached.
- AUTOCLIP defaults to GLM-5.3-Flash for lower-cost inference. Flash is not automatically free: Standard API usage is billed according to Z.AI pricing and account billing settings. Check balance, usage bundle, and pay-as-you-go settings before making live requests.

Adding the secret enables Z.AI as a fallback; it does not itself authorize video rendering, Google Drive uploads, queue execution, or deployment.

## Validation

Automated tests mock HTTP responses. They validate endpoint construction, model selection, response parsing, authentication failures, rate limits, timeouts, network errors, and reachability of the fourth provider without sending a live request to Z.AI.

## Z.AI error diagnosis

Z.AI returns both an HTTP status and an inner business error code. AUTOCLIP's manual connectivity probe records the HTTP status and recognized numeric business code, but deliberately does not print the provider's raw error message or response body.

Important examples:

- `1113`: insufficient balance or no applicable API usage package. This is not a transient request-rate limit; do not retry.
- `1302`: request-rate limit. Reduce request concurrency and wait before a later attempt.
- `1305`: temporary provider overload. Defer and retry later with bounded backoff.
- `1308` / `1310`: usage allowance exhausted; check the provider's reset time.
- `1311`: selected model is not included in the current subscription.
- `1315`: key is restricted to enterprise Coding Plan scenarios; verify that the key product matches the API endpoint.
- `1313`: Fair Usage Policy restriction; contact provider support rather than rotating keys.

The manual connectivity workflow intentionally makes one request only and never retries. It cannot repair account balance, subscription entitlement, or provider-side restrictions. Consult the [official Z.AI error-code reference](https://docs.z.ai/api-reference/api-code), [API introduction](https://docs.z.ai/api-reference/introduction), and [model documentation](https://docs.z.ai/guides/overview/latest-model) before changing billing or key configuration.
