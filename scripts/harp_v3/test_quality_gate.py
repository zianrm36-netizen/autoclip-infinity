#!/usr/bin/env python3
"""Tests for the HARP deterministic candidate quality gate."""
import sys
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from quality_gate import validate_candidates


def candidate(start=0, end=30, score=80, category="HARP", evidence="real transcript"):
    return {
        "tipe": "harp",
        "harp_version": "4.0",
        "harp_eligible": True,
        "alasan_gugur": None,
        "category": "HOOK",
        "start_seconds": start,
        "end_seconds": end,
        "rule_score": score,
        "evidence": evidence,
        "segmen": {
            "hook": {"start": start, "end": start + 2, "skor": 8, "sentence_boundary": True},
            "attention": {"start": start + 2, "end": start + 10, "skor": 8},
            "reveal": {"start": start + 15, "end": start + 17, "skor": 8, "sentence_boundary": True},
            "payoff": {"start": end - 2.5, "end": end - 0.5, "skor": 8, "sentence_boundary": True},
        },
        "reveal_position_ratio": 0.5,
        "attention_max_gap_seconds": 1.0,
    }


class TestQualityGate(unittest.TestCase):
    def test_rejects_hook_below_six_even_if_marked_eligible(self):
        weak = candidate()
        weak["segmen"]["hook"]["skor"] = 5.9
        accepted, rejected = validate_candidates([weak], 120)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "hook_score_below_6")

    def test_rejects_payoff_below_six_even_if_marked_eligible(self):
        weak = candidate()
        weak["segmen"]["payoff"]["skor"] = 5.9
        accepted, rejected = validate_candidates([weak], 120)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "payoff_score_below_6")

    def test_rejects_reveal_outside_window_even_if_marked_eligible(self):
        weak = candidate()
        weak["reveal_position_ratio"] = 0.39
        accepted, rejected = validate_candidates([weak], 120)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "reveal_outside_40_75_percent")

    def test_rejects_wrong_harp_version(self):
        old = candidate()
        old["harp_version"] = "3.5"
        accepted, rejected = validate_candidates([old], 120)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "unsupported_harp_version")

    def test_requires_structured_harp_schema(self):
        legacy = {
            "category": "HOOK", "start_seconds": 0, "end_seconds": 20,
            "rule_score": 80, "evidence": "old candidate",
        }
        accepted, rejected = validate_candidates([legacy], 120)
        self.assertEqual(accepted, [])
        self.assertEqual(
            rejected[0]["reason"], "missing_or_rejected_structured_harp_decision"
        )

    def test_preserves_payoff_breath_beyond_last_subtitle_cue(self):
        item = candidate(start=0, end=25.5)
        item["segmen"]["payoff"]["end"] = 25
        accepted, rejected = validate_candidates([item], 25)
        self.assertEqual(accepted, [item])
        self.assertEqual(rejected, [])

    def test_accepts_valid_candidate(self):
        accepted, rejected = validate_candidates([candidate()], 120)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])

    def test_rejects_out_of_bounds_and_invalid_timestamps(self):
        accepted, rejected = validate_candidates(
            [candidate(start=-1), candidate(start=30, end=130), candidate(start=10, end=10)],
            120,
        )
        self.assertEqual(accepted, [])
        self.assertEqual(
            [item["reason"] for item in rejected],
            ["outside_source_bounds", "outside_source_bounds", "outside_source_bounds"],
        )

    def test_rejects_invalid_scores_and_empty_evidence(self):
        accepted, rejected = validate_candidates(
            [candidate(score=101), candidate(evidence="  ")], 120
        )
        self.assertEqual(accepted, [])
        self.assertEqual(
            {item["reason"] for item in rejected},
            {"invalid_score", "missing_evidence"},
        )

    def test_keeps_strongest_same_category_overlap(self):
        weak = candidate(start=0, end=30, score=55)
        strong = candidate(start=2, end=32, score=95)
        accepted, rejected = validate_candidates([weak, strong], 120)
        self.assertEqual(accepted, [strong])
        self.assertEqual(rejected[0]["reason"], "same_category_overlap")

    def test_suppresses_overlapping_harp_clips(self):
        first = candidate(start=0, end=30, score=80)
        second = candidate(start=2, end=32, score=70)
        accepted, rejected = validate_candidates([first, second], 120)
        self.assertEqual(accepted, [first])
        self.assertEqual(rejected[0]["reason"], "same_category_overlap")

    def test_rejects_excessive_duration(self):
        accepted, rejected = validate_candidates(
            [candidate(start=0, end=91)], 120
        )
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "duration_exceeds_limit")

    def test_handles_non_object_candidate(self):
        accepted, rejected = validate_candidates([None, candidate()], 120)
        self.assertEqual(accepted, [candidate()])
        self.assertEqual(rejected[0]["reason"], "candidate_not_object")

    def test_rejects_invalid_source_duration(self):
        for duration in (0, -1, float("nan"), float("inf")):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    validate_candidates([], duration)


if __name__ == "__main__":
    unittest.main()
