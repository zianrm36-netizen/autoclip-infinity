# AI Producer Studio — Phase 6: Continuous Learning & Performance Intelligence

## Goal

Turn real creator-performance observations into cautious, evidence-led creative insights. Phase 6 does not train a model automatically and does not promise virality. It builds a reproducible analytics contract that later phases can consume.

## Data intake

The first release accepts a user-provided JSON export or a manually prepared JSON file with a top-level `clips` array. Each row represents one clip snapshot and includes:

- Required identity: `clip_id`, `platform`, `campaign_type`, timezone-aware `captured_at`, and `views`.
- Optional engagement: `likes`, `comments`, `shares`, `saves`.
- Optional retention: `average_watch_seconds`, `video_duration_seconds`, `completion_rate` (0–1 fraction).
- Optional conversion: `link_clicks`, `conversions`.
- Optional bounded creative descriptors: `hook_type`, `campaign_angle`, `format`, `cta_type`.

Missing values remain null; they are not fabricated as zero. Duplicate snapshots for the same platform/clip are rejected in this initial version; provide one consistent snapshot per clip.

## Analysis

Run the analyzer in a Python environment with the repository available:

```bash
python -m scripts.pipeline.performance_intelligence metrics.json --output performance_intelligence.json
```

The analyzer derives engagement rate, watch ratio, click-through rate, and conversion-per-click only when their denominators exist. It groups data by platform and campaign type, never ranks TikTok against YouTube or combines different campaign classes.

A learning signal requires at least five distinct clips in the same platform/campaign group and at least 100 views per clip. A creative-feature association additionally requires at least three eligible clips for that feature value. Results are descriptive associations, not causal conclusions. Small samples remain `insufficient_sample` or `descriptive_only`.

## Safety and boundaries

- No TikTok/Shopee scraping, unofficial endpoints, credential collection, or account connection.
- No automatic posting, scheduling, ad spend, purchase, or Drive write.
- No automatic model training or parameter mutation.
- Performance insights are advisory only. They cannot create HARP candidates, change timestamps, bypass HARP v4 gates, or truncate Hook/Payoff.
- The module does not fetch or transmit metrics; the operator supplies the JSON file.
- No paid provider, API key, secret, or new external service is required.

## Validation

CI tests use synthetic metric rows only. They cover normalization, platform isolation, missing values, sample thresholds, duplicate rejection, invalid rates, and immutable no-side-effect permissions. Real creator metrics and platform-specific export compatibility remain unverified until a user supplies an export.
