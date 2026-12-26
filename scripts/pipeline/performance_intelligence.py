"""Evidence-led, platform-scoped performance learning for AUTOCLIP.

This module analyzes user-provided/exported metric snapshots only. It never fetches
platform data, changes HARP decisions, posts content, or authorizes spend.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

SCHEMA_VERSION = "1.0"
MIN_VIEWS_PER_CLIP = 100
MIN_CLIPS_PER_GROUP = 5
MIN_FEATURE_GROUP_CLIPS = 3
MAX_ROWS = 5000
MAX_FEATURE_VALUE = 64
ALLOWED_FEATURES = {"hook_type", "campaign_angle", "format", "cta_type"}


def _number(value: Any, name: str, *, required: bool = False) -> float | None:
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return result


def _timestamp(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("captured_at must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("captured_at must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("captured_at must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _validate_row(row: Any) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise ValueError("each metric row must be an object")
    clip_id = row.get("clip_id")
    platform = row.get("platform")
    campaign = row.get("campaign_type")
    if not isinstance(clip_id, str) or not clip_id.strip() or len(clip_id) > 128:
        raise ValueError("clip_id must be a non-empty string up to 128 chars")
    if not isinstance(platform, str) or not platform.strip() or len(platform) > 40:
        raise ValueError("platform must be a non-empty string up to 40 chars")
    if not isinstance(campaign, str) or not campaign.strip() or len(campaign) > 64:
        raise ValueError("campaign_type must be a non-empty string up to 64 chars")
    views = _number(row.get("views"), "views", required=True)
    likes = _number(row.get("likes", 0), "likes", required=True)
    comments = _number(row.get("comments", 0), "comments", required=True)
    shares = _number(row.get("shares", 0), "shares", required=True)
    saves = _number(row.get("saves", 0), "saves", required=True)
    average_watch = _number(row.get("average_watch_seconds"), "average_watch_seconds")
    duration = _number(row.get("video_duration_seconds"), "video_duration_seconds")
    completion = _number(row.get("completion_rate"), "completion_rate")
    clicks = _number(row.get("link_clicks"), "link_clicks")
    conversions = _number(row.get("conversions"), "conversions")
    if any(value > views for value in (likes, comments, shares, saves)):
        raise ValueError("engagement counts cannot exceed views")
    if average_watch is not None and (duration is None or duration <= 0):
        raise ValueError("video_duration_seconds is required with average_watch_seconds")
    if duration is not None and duration <= 0:
        raise ValueError("video_duration_seconds must be positive")
    if average_watch is not None and duration is not None and average_watch > duration * 3:
        raise ValueError("average_watch_seconds is implausibly high for the clip duration")
    if completion is not None and completion > 1:
        raise ValueError("completion_rate must be a fraction between 0 and 1")
    if clicks is not None and clicks > views:
        raise ValueError("link_clicks cannot exceed views")
    if conversions is not None and clicks is not None and conversions > clicks:
        raise ValueError("conversions cannot exceed link_clicks")
    features = row.get("creative_features", {})
    if not isinstance(features, dict) or set(features) - ALLOWED_FEATURES:
        raise ValueError("creative_features contains unsupported fields")
    normalized_features = {}
    for key, value in features.items():
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_FEATURE_VALUE:
            raise ValueError(f"creative_features.{key} must be a short non-empty string")
        normalized_features[key] = value.strip().lower()
    return {
        "clip_id": clip_id.strip(),
        "platform": platform.strip().lower(),
        "campaign_type": campaign.strip().lower(),
        "captured_at": _timestamp(row.get("captured_at")),
        "views": views,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "saves": saves,
        "average_watch_seconds": average_watch,
        "video_duration_seconds": duration,
        "completion_rate": completion,
        "link_clicks": clicks,
        "conversions": conversions,
        "creative_features": normalized_features,
    }


def analyze_performance_data(payload: Any) -> dict[str, Any]:
    """Normalize snapshots and return conservative descriptive learning signals."""
    rows = payload.get("clips") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f"payload.clips must be a list of at most {MAX_ROWS} rows")
    validated = [_validate_row(row) for row in rows]
    seen = set()
    for row in validated:
        key = (row["platform"], row["clip_id"])
        if key in seen:
            raise ValueError("duplicate clip_id per platform; provide one snapshot per clip")
        seen.add(key)

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in validated:
        views = row["views"]
        row["engagement_rate"] = (
            (row["likes"] + row["comments"] + row["shares"] + row["saves"]) / views
            if views > 0 else None
        )
        row["watch_ratio"] = (
            row["average_watch_seconds"] / row["video_duration_seconds"]
            if row["average_watch_seconds"] is not None else None
        )
        row["click_through_rate"] = row["link_clicks"] / views if row["link_clicks"] is not None and views else None
        row["conversion_rate"] = (
            row["conversions"] / row["link_clicks"]
            if row["conversions"] is not None and row["link_clicks"] else None
        )
        groups[(row["platform"], row["campaign_type"])].append(row)

    summaries = []
    for (platform, campaign), items in sorted(groups.items()):
        eligible = [item for item in items if item["views"] >= MIN_VIEWS_PER_CLIP]
        summary = {
            "platform": platform,
            "campaign_type": campaign,
            "clips_observed": len(items),
            "clips_meeting_view_floor": len(eligible),
            "median_views": median(item["views"] for item in items),
            "median_engagement_rate": median([item["engagement_rate"] for item in eligible if item["engagement_rate"] is not None]) if eligible else None,
            "median_watch_ratio": median([item["watch_ratio"] for item in eligible if item["watch_ratio"] is not None]) if any(item["watch_ratio"] is not None for item in eligible) else None,
            "median_completion_rate": median([item["completion_rate"] for item in eligible if item["completion_rate"] is not None]) if any(item["completion_rate"] is not None for item in eligible) else None,
            "status": "descriptive_only",
            "feature_signals": [],
        }
        if len(eligible) < MIN_CLIPS_PER_GROUP:
            summary["status"] = "insufficient_sample"
        else:
            feature_buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
            for item in eligible:
                for feature, value in item["creative_features"].items():
                    feature_buckets[(feature, value)].append(item)
            for (feature, value), bucket in sorted(feature_buckets.items()):
                if len(bucket) < MIN_FEATURE_GROUP_CLIPS:
                    continue
                rates = [item["engagement_rate"] for item in bucket if item["engagement_rate"] is not None]
                if not rates:
                    continue
                feature_signals.append({
                    "feature": feature,
                    "value": value,
                    "clips": len(bucket),
                    "median_engagement_rate": median(rates),
                    "interpretation": "observed_association_not_causation",
                }) if False else None
                summary["feature_signals"].append({
                    "feature": feature,
                    "value": value,
                    "clips": len(bucket),
                    "median_engagement_rate": median(rates),
                    "interpretation": "observed_association_not_causation",
                })
            summary["status"] = "learning_signal_available" if summary["feature_signals"] else "descriptive_only"
        summaries.append(summary)

    return {
        "schema_version": SCHEMA_VERSION,
        "status": "analyzed" if validated else "awaiting_metrics",
        "source": "user_supplied_or_official_export",
        "rows_analyzed": len(validated),
        "minimum_views_per_clip": MIN_VIEWS_PER_CLIP,
        "minimum_clips_per_group": MIN_CLIPS_PER_GROUP,
        "groups": summaries,
        "clips": validated,
        "limitations": [
            "Metrics are snapshots and may represent different clip ages.",
            "Comparisons are scoped to the same platform and campaign type.",
            "Feature signals are descriptive associations, not causal proof.",
            "No signal is produced from groups below the sample and view thresholds.",
            "Missing metrics remain unavailable; they are never imputed as zero.",
        ],
        "execution_authorized": False,
        "drive_write_authorized": False,
        "posting_authorized": False,
        "ad_spend_authorized": False,
        "harp_override_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze user-provided AUTOCLIP performance metrics.")
    parser.add_argument("input", type=Path, help="JSON file containing a top-level clips array")
    parser.add_argument("--output", type=Path, default=Path("performance_intelligence.json"))
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    result = analyze_performance_data(payload)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": result["status"], "rows_analyzed": result["rows_analyzed"], "output": str(args.output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
