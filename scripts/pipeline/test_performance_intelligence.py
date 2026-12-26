from __future__ import annotations

import unittest
from datetime import datetime, timezone

from scripts.pipeline.performance_intelligence import analyze_performance_data


def row(index: int, *, platform: str = "tiktok", campaign: str = "affiliate_promotion", views: int = 500):
    return {
        "clip_id": f"clip-{index}",
        "platform": platform,
        "campaign_type": campaign,
        "captured_at": "2026-12-27T00:00:00Z",
        "views": views,
        "likes": 50,
        "comments": 5,
        "shares": 4,
        "saves": 6,
        "average_watch_seconds": 12,
        "video_duration_seconds": 20,
        "completion_rate": 0.35,
        "link_clicks": 10,
        "conversions": 2,
        "creative_features": {"hook_type": "curiosity", "campaign_angle": "before_after"},
    }


class TestPerformanceIntelligence(unittest.TestCase):
    def test_empty_payload_waits_for_real_metrics(self):
        result = analyze_performance_data({"clips": []})
        self.assertEqual(result["status"], "awaiting_metrics")
        self.assertEqual(result["rows_analyzed"], 0)

    def test_normalizes_rates_without_cross_platform_comparison(self):
        rows = [row(i) for i in range(5)] + [row(10 + i, platform="youtube") for i in range(5)]
        result = analyze_performance_data({"clips": rows})
        self.assertEqual(len(result["groups"]), 2)
        tiktok = next(group for group in result["groups"] if group["platform"] == "tiktok")
        self.assertAlmostEqual(tiktok["median_engagement_rate"], 0.13)
        self.assertAlmostEqual(tiktok["median_watch_ratio"], 0.6)
        self.assertEqual(tiktok["status"], "learning_signal_available")
        self.assertTrue(all(group["status"] == "learning_signal_available" for group in result["groups"]))

    def test_small_samples_do_not_produce_learning_signals(self):
        result = analyze_performance_data({"clips": [row(i) for i in range(4)]})
        self.assertEqual(result["groups"][0]["status"], "insufficient_sample")
        self.assertEqual(result["groups"][0]["feature_signals"], [])

    def test_low_view_clips_do_not_count_toward_sample(self):
        result = analyze_performance_data({"clips": [row(i, views=99) for i in range(6)]})
        self.assertEqual(result["groups"][0]["status"], "insufficient_sample")

    def test_missing_metrics_are_not_imputed(self):
        item = row(1)
        item.pop("average_watch_seconds")
        item.pop("video_duration_seconds")
        item.pop("completion_rate")
        result = analyze_performance_data({"clips": [item]})
        self.assertIsNone(result["clips"][0]["watch_ratio"])
        self.assertIsNone(result["groups"][0]["median_watch_ratio"])
        self.assertIsNone(result["groups"][0]["median_completion_rate"])

    def test_rejects_duplicate_platform_clip_snapshot(self):
        with self.assertRaisesRegex(ValueError, "duplicate clip_id"):
            analyze_performance_data({"clips": [row(1), row(1)]})

    def test_rejects_invalid_rates_and_booleans(self):
        item = row(1)
        item["completion_rate"] = 1.2
        with self.assertRaisesRegex(ValueError, "completion_rate"):
            analyze_performance_data({"clips": [item]})
        item = row(2)
        item["views"] = True
        with self.assertRaisesRegex(ValueError, "views"):
            analyze_performance_data({"clips": [item]})

    def test_rejects_naive_timestamps_and_unknown_features(self):
        item = row(1)
        item["captured_at"] = "2026-12-27T00:00:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            analyze_performance_data({"clips": [item]})
        item = row(2)
        item["creative_features"] = {"face_tracking": "true"}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            analyze_performance_data({"clips": [item]})

    def test_rejects_conversion_without_click_denominator(self):
        item = row(1)
        item.pop("link_clicks")
        with self.assertRaisesRegex(ValueError, "link_clicks is required"):
            analyze_performance_data({"clips": [item]})

    def test_never_authorizes_side_effects_or_harp_override(self):
        result = analyze_performance_data({"clips": [row(i) for i in range(5)]})
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])
        self.assertFalse(result["posting_authorized"])
        self.assertFalse(result["ad_spend_authorized"])
        self.assertFalse(result["harp_override_authorized"])


if __name__ == "__main__":
    unittest.main()
