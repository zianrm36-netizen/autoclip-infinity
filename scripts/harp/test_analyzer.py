import unittest

from scripts.harp.analyzer import (
    select_diverse,
    signal_score,
    silence_ratio,
)


class HarpAnalyzerUnitTests(unittest.TestCase):
    def test_silence_ratio_counts_only_overlap(self):
        intervals = [(2.0, 5.0), (8.0, 12.0)]
        self.assertAlmostEqual(silence_ratio(0.0, 10.0, intervals), 0.5)

    def test_silence_ratio_is_zero_without_overlap(self):
        self.assertEqual(silence_ratio(0.0, 2.0, [(3.0, 4.0)]), 0.0)

    def test_signal_score_stays_in_expected_range(self):
        score = signal_score(scene_count=4, active_ratio=0.75, duration=10.0)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 100.0)

    def test_diverse_selection_respects_clip_spacing(self):
        candidates = [
            {"start_seconds": 0, "combined_score": 99},
            {"start_seconds": 10, "combined_score": 98},
            {"start_seconds": 30, "combined_score": 97},
            {"start_seconds": 65, "combined_score": 96},
        ]
        selected = select_diverse(candidates, limit=3, clip_length=30)
        starts = [item["start_seconds"] for item in selected]
        self.assertEqual(starts, [0, 30, 65])
        for index, start in enumerate(starts):
            for other in starts[index + 1:]:
                self.assertGreaterEqual(abs(other - start), 30)


if __name__ == "__main__":
    unittest.main()
