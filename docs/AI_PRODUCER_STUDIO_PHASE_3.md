# AUTOCLIP AI Producer Studio — Phase 3

Status: campaign intelligence and campaign-aware editing direction implemented in staging.

## What changed

1. **Campaign classification:** the AI Router classifies source material as product review, affiliate promotion, restoration/transformation, tutorial, entertainment, vlog, or general.
2. **Evidence-led strategy:** the strategy includes confidence, evidence basis, audience promise, creative angle, hook strategy, narrative arc, and CTA strategy. Transcript excerpts, timestamped visual observations, and HARP candidate evidence are bounded before they reach the model.
3. **Campaign-aware editing:** the editing director receives the campaign strategy and uses it to adapt overlays and visual direction for already verified candidates.
4. **Auditable artifact:** the pipeline writes `campaign_strategy.json` and reports campaign status/type in `pipeline_report.json`.

## Guardrails

- The model must not invent prices, discounts, product benefits, specifications, brands, results, or affiliate intent that is not supported by source evidence.
- Unknown/ambiguous content should be classified as `general` with lower confidence.
- Campaign intelligence cannot create candidates, change timestamps, bypass AI verification, issue FFmpeg commands, or alter rendering authorization.
- Strategy failure is explicitly marked unavailable; the existing safe editing path remains in place.
- `execution_authorized=false` and `drive_write_authorized=false`; processing and Drive publication remain separately consent-gated.
- Uses the existing AI Router and configured free-tier providers. No new provider, key, paid service, secret, or billing requirement was added.

## Validation boundary

Unit tests cover strict strategy parsing, unsupported categories, invalid confidence, bounded evidence, provider failure, and empty input. Pipeline integration tests prove the strategy artifact is persisted and passed to the editing director. These tests use mocks; live campaign classification and real-video accuracy still require a separately approved processing run.
