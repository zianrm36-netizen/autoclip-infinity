# Z.AI Free Flash Models

AUTOCLIP INFINITY restricts Z.AI calls to the three approved free Flash model IDs below. This allowlist is enforced in code before any HTTP request; an unapproved model fails closed without contacting Z.AI.

## Approved models

| Model ID | Allowed use | Selection |
|---|---|---|
| `glm-4.5-flash` | Text, reasoning, AI decisions | Default Z.AI text model (live probe: HTTP 200, valid response, ~3.2 s) |
| `glm-4.7-flash` | Text, reasoning, alternate tasks | One-step fallback / optional text override (live probe timed out at ~45.5 s) |
| `glm-4.6v-flash` | Vision / image input | Selected automatically for multimodal image messages |

No other Z.AI model ID is permitted. In particular, paid models such as `glm-5.3-flash` are rejected locally.

## Configuration

- GitHub Actions secret: `ZAI_API_KEY`
- Optional text model override: `ZAI_MODEL` (only `glm-4.5-flash` or `glm-4.7-flash`; default is `glm-4.5-flash`)
- Optional vision model override: `ZAI_VISION_MODEL` (must be `glm-4.6v-flash`)
- Standard API base URL: `https://api.z.ai/api/paas/v4`
- Chat completions endpoint: `/chat/completions`
- Authentication: HTTP Bearer token

The adapter automatically selects `glm-4.6v-flash` when a multimodal message contains an image. It rejects image requests using text-only models and rejects vision-model calls for text-only messages. The direct connectivity workflow is a text-only check and is pinned to the two-model probe matrix (`glm-4.5-flash` and `glm-4.7-flash`). The video Visual Intelligence stage also prefers `glm-4.6v-flash` through Z.AI when `ZAI_API_KEY` is available; if no Z.AI key is configured, its existing Gemini path remains available.

The API key is read only from the process environment and is never written to source files or logs.

## Routing and cost controls

- Provider order: Groq, Gemini, OpenRouter, then Z.AI.
- Z.AI is included only when `ZAI_API_KEY` is present.
- The router has a hard maximum of four provider calls per individual `route_call`.
- AI Producer Chat and the full pipeline use one attempt per provider, so retries cannot consume the budget before Z.AI is reached.
- AUTOCLIP's Z.AI integration is restricted to the three free Flash models above. Provider-side quotas, availability, and account eligibility still apply; the allowlist prevents accidental use of other model IDs but cannot guarantee provider uptime or entitlement.

Adding the secret enables Z.AI as a fallback; it does not itself authorize video rendering, Google Drive uploads, queue execution, or deployment.

## Validation

Automated tests mock HTTP responses. They validate endpoint construction, the default free model (`glm-4.5-flash`), the allowed text override, automatic vision-model selection for image messages, rejection of paid/unapproved models before network access, response parsing, authentication failures, rate limits, timeouts, and network errors. The automated tests mock HTTP responses. A separate live probe (run #52016267928, matrix Run #7) observed `glm-4.5-flash` returning HTTP 200 with a valid non-empty response in ~3.2 seconds, while `glm-4.7-flash` timed out after ~45.5 seconds. This single live observation supports the current default choice but does not guarantee future latency or uptime.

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

The manual connectivity workflow intentionally makes one request only and never retries. It cannot repair account eligibility, quota, or provider-side restrictions. Consult the [official Z.AI error-code reference](https://docs.z.ai/api-reference/api-code), [API introduction](https://docs.z.ai/api-reference/introduction), and [quick start](https://docs.z.ai/guides/overview/quick-start) before changing billing or key configuration.
