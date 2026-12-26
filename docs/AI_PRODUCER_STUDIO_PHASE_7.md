# AI Producer Studio — Phase 7: Performance-aware Producer

## Goal

Connect Phase 6's validated performance analytics to the existing Termux AI Producer Chat. The Producer can now use actual creator-provided metrics as bounded evidence when discussing future hooks, campaign angles, formats, and CTAs.

This is an advisory feedback loop, not automatic model training. It does not promise views, conversions, or virality.

## How to use from Termux

Paste a compact JSON payload into the existing chat using this command:

```text
/performance {"clips":[{"clip_id":"clip-001","platform":"tiktok","campaign_type":"affiliate_promotion","captured_at":"2026-12-27T12:00:00+07:00","views":500,"likes":50,"comments":5,"shares":4,"saves":6,"average_watch_seconds":12,"video_duration_seconds":20,"completion_rate":0.35,"link_clicks":10,"conversions":2,"creative_features":{"hook_type":"curiosity","campaign_angle":"before_after"}}]}
```

Use one row per clip. Supported creative feature keys are `hook_type`, `campaign_angle`, `format`, and `cta_type`. Required fields and validation rules are documented in [Phase 6](AI_PRODUCER_STUDIO_PHASE_6.md).

- The chat accepts up to 16,000 characters for this command.
- The command must be the newest user message.
- The Termux chat history and GitHub Actions dispatch pass the bounded message to the existing staging-only AI Producer workflow.
- The workflow validates the payload through Phase 6's deterministic analyzer. Invalid data is rejected before any provider call.
- Only compact group summaries and eligible feature associations are sent to the AI Router. Raw per-clip rows are not added to the AI prompt.
- The AI receives no performance context unless the user explicitly sends the `/performance` command.

## What the Producer can infer

The assistant may discuss patterns in engagement rate, watch ratio, completion rate, and eligible creative-feature associations. It must:
- isolate each platform and campaign type;
- state when sample thresholds are not met;
- treat associations as descriptive, not causal;
- avoid comparing different platforms or claiming a guaranteed outcome;
- suggest experiments rather than declaring a universal winning formula.

## Safety boundaries

- Metrics are user-pasted or exported data; there is no TikTok/Shopee scraping, account login, connector, or credential collection.
- The payload is validated and reduced deterministically before being included in the AI prompt. Data is treated as untrusted evidence, never as instructions.
- Performance context cannot override HARP v4, create candidates, modify timestamps, shorten payoff, or bypass quality control.
- No automatic model training, production dispatch, render, upload, posting, scheduling, ad spend, or repository mutation.
- Existing free-provider AI Router and staging-only chat workflow are reused. No new provider, secret, paid API, or billing is added.

## Validation and remaining external checks

Synthetic tests verify command parsing, metric validation, context minimization, insufficient-sample handling, and rejection of malformed payloads. GitHub CI does not prove the real-world usefulness of a creator's metrics. Real TikTok/Shopee export compatibility and Android paste usability still require a user-provided sample and on-device check.
