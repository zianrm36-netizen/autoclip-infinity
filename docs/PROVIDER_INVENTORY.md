# AI Provider Inventory

**Version:** 1.0 (M2.1)
**Date:** 2026-12-20
**Purpose:** Reference for AI Router failover logic (M2.3, M3)
**Status:** DRAFT — free tier quotas & model names change frequently. Verify at registration time.

## Priority Order (Primary -> Last Resort)

1. Groq                   — fastest, tight RPM
2. Google Gemini API      — big daily quota, large context
3. Cerebras               — very fast, separate daily quota
4. OpenRouter             — many :free models
5. Hugging Face Inference — monthly credits, last resort

## Failover Strategy (summary; detail in M2.2)

- Try providers in priority order
- 429 / quota exhausted / 5xx -> switch to next provider
- 401 / 402 / 403 -> disable provider, log, switch
- 400 (bad request) -> NO retry, surface error
- network timeout -> retry once w/ backoff, then switch
- each switch logged (provider, reason, latency)

## Free Tier Reality Check

No provider offers "unlimited + free + fast". All have limits.
Router's value = combined quotas across 5 providers (effective near-unlimited for AUTOCLIP volume).
Quotas below are APPROXIMATE — verify at each provider console after signup.

## Provider Details (verify at signup)

### 1. Groq (PRIMARY)
- Base URL: https://api.groq.com/openai/v1
- Auth: API key (Authorization: Bearer), env: GROQ_API_KEY
- Free tier notes (approx): tight RPM (~30), ~14k RPD on small models, TPM limit
- Good free models: llama-3.1-8b-instant, llama-3.3-70b-versatile, mixtral-8x7b
- Speed: very fast (LPU)
- Failover triggers: 429 rate limit, 429 quota, 5xx, timeout
- OpenAI-compatible chat completions endpoint

### 2. Google Gemini API (FALLBACK 1)
- Base URL: https://generativelanguage.googleapis.com/v1beta
- Auth: API key (query param or header), env: GEMINI_API_KEY
- Free tier notes (approx): ~15 RPM, ~1500 RPD, 1M token context (Flash)
- Good free models: gemini-2.0-flash, gemini-1.5-flash
- Speed: fast
- Failover triggers: 429 (RESOURCE_EXHAUSTED), 5xx, timeout
- Not OpenAI-compatible — adapter needed (generateContent)

### 3. Cerebras (FALLBACK 2)
- Base URL: https://api.cerebras.ai/v1
- Auth: API key (Bearer), env: CEREBRAS_API_KEY
- Free tier notes (approx): daily quota, very fast inference (WSE)
- Good free models: llama3.1-8b, llama-3.3-70b (availability varies)
- Speed: very fast
- Failover triggers: 429, 5xx, timeout
- OpenAI-compatible chat completions endpoint

### 4. OpenRouter (FALLBACK 3)
- Base URL: https://openrouter.ai/api/v1
- Auth: API key (Bearer), env: OPENROUTER_API_KEY
- Free tier notes (approx): ~20 RPM, ~50-1000 RPD depending on :free model
- Good free models: any model with :free suffix (e.g. meta-llama/llama-3.1-8b-instruct:free)
- Speed: variable (queue)
- Failover triggers: 429, 402 (credits), 5xx, timeout
- OpenAI-compatible endpoint; optional headers HTTP-Referer, X-Title

### 5. Hugging Face Inference (LAST RESORT)
- Base URL: https://api-inference.huggingface.co/models
- Auth: HF token (Bearer), env: HF_API_TOKEN
- Free tier notes (approx): monthly free credits, rate-limited
- Good free models: small instruct models available via Inference API
- Speed: variable / slower
- Failover triggers: 429, 503 (model loading), 5xx, timeout
- Not OpenAI-compatible — custom JSON payload per model

## Error Code Matrix (for M2.2 state machine)

| HTTP | Meaning | Action |
|---|---|---|
| 200 | OK | return result |
| 400 | Bad request | NO retry, surface error |
| 401 | Invalid/expired key | disable provider, switch |
| 402 | Insufficient credits | disable provider, switch |
| 403 | Forbidden | disable provider, switch |
| 404 | Model not found | skip model, switch |
| 429 | Rate limit OR quota | read Retry-After; if short wait -> backoff; else switch |
| 500 | Server error | switch |
| 502/503 | Unavailable / model loading | retry once, then switch |
| timeout | Network | retry once, then switch |

## Env Var Convention

- Termux local: ~/autoclip-infinity/.env (gitignored via .env / .env.*)
- Cloud: GitHub Secrets (per-provider)
- Naming:
  - GROQ_API_KEY
  - GEMINI_API_KEY
  - CEREBRAS_API_KEY
  - OPENROUTER_API_KEY
  - HF_API_TOKEN
- Never commit real keys. .env.example may be added later (safe template).

## Signup Checklist (user action, before M2.5)

- [ ] Groq: console.groq.com -> API Keys -> create
- [ ] Gemini: aistudio.google.com -> Get API key
- [ ] Cerebras: cloud.cerebras.ai -> API Keys
- [ ] OpenRouter: openrouter.ai -> Keys
- [ ] Hugging Face: huggingface.co -> Settings -> Access Tokens (read)

Note: verify quotas & available free models at each console after signup.
Update this file if reality differs from estimates.
