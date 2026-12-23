#!/usr/bin/env python3
"""Tests for the HARP deterministic candidate quality gate."""
import sys
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from quality_gate import validate_candidates


def candidate(start=0, end=20, score=80, category="HOOK", evidence="real transcript"):
    return {
        "category": category,
        "start_seconds": start,
        "end_seconds": end,
        "rule_score": score,
        "evidence": evidence,
    }


class TestQualityGate(unittest.TestCase):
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
        weak = candidate(start=0, end=20, score=55)
        strong = candidate(start=2, end=22, score=95)
        accepted, rejected = validate_candidates([weak, strong], 120)
        self.assertEqual(accepted, [strong])
        self.assertEqual(rejected[0]["reason"], "same_category_overlap")

    def test_allows_different_categories_to_overlap(self):
        hook = candidate(category="HOOK")
        reveal = candidate(category="REVEAL", score=70)
        accepted, rejected = validate_candidates([hook, reveal], 120)
        self.assertEqual(len(accepted), 2)
        self.assertEqual(rejected, [])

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
