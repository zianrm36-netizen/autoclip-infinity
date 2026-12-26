# AUTOCLIP AI Supervisor — Phase 26: Router Runtime Integration

## Scope
- Connects the Phase 25 provider planner/classifier to the live AIClipRouter call path.
- Preserves existing provider health ordering, circuit-breaker state, cooldowns, and short retry behavior.
- Enforces one global hard cap of three provider API attempts per `route_call`, across all configured providers.
- Emits sanitized structured metadata for provider plans, outcome categories, remaining attempts, and exhausted budgets.
- Falls through to the next available provider after transient/provider availability failures; disables providers after authentication/access failures; stops on invalid requests.

## Safety and cost controls
- The cap is global per router call, not three attempts per provider.
- Existing configured provider order is preserved after health-state ordering.
- A single call cannot fan out beyond three actual adapter invocations even if `AI_ROUTER_MAX_RETRIES` is configured higher.
- No API key values are added to plan metadata or logs.
- Provider responses are not logged by this integration.
- This phase does not alter RENDER consent, Drive upload consent, Bridge queue behavior, or production deployment.

## Validation
Run:
```bash
python -m unittest discover -s router/tests -t . -v
python -m unittest scripts.test_provider_intelligence -v
```

New runtime tests cover provider-to-provider failover, the global three-call ceiling, and disabling an authentication-failing provider before moving to the next provider.

## Limitations
Tests use deterministic mocked adapters. They prove runtime routing behavior without consuming real Groq, Gemini, or OpenRouter quota. Live provider API availability and real quota/failover remain unverified.
