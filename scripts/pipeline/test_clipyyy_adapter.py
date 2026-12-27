"""Contract tests for the Clipyyy/HARP adapter."""
from __future__ import annotations

import unittest

from scripts.pipeline.clipyyy_adapter import map_harp_candidates, validate_harp_candidate


def candidate():
    return {
        "start_seconds": 10.0,
        "end_seconds": 45.0,
        "editorial_score": 8.4,
        "category": "HARP",
        "stages": {
            "hook": {"start_seconds": 10.0, "end_seconds": 12.0, "text": "Pernyataan mengejutkan", "score": 8, "sentence_boundary": True},
            "attention": {"start_seconds": 12.0, "end_seconds": 21.0, "text": "Konteks dan pertanyaan", "score": 8, "sentence_boundary": True},
            "reveal": {"start_seconds": 25.0, "end_seconds": 32.0, "text": "Hasil yang terungkap", "score": 8, "sentence_boundary": True},
            "payoff": {"start_seconds": 33.0, "end_seconds": 44.0, "text": "Kesimpulan yang menjawab hook", "score": 9, "sentence_boundary": True},
        },
    }


class ClipyyyAdapterContractTests(unittest.TestCase):
    def test_maps_verified_harp_candidate_to_renderer_contract(self):
        mapped = map_harp_candidates([candidate()], 60)
        self.assertEqual(len(mapped), 1)
        self.assertEqual(mapped[0]["rule_score"], 8.4)
        self.assertEqual(mapped[0]["subtitle_style"], "bold")

    def test_maps_native_autoclip_segmen_schema(self):
        item = candidate()
        item["segmen"] = {
            name: {
                "start": stage["start_seconds"],
                "end": stage["end_seconds"],
                "teks": stage["text"],
                "skor": stage["score"],
                "sentence_boundary": stage["sentence_boundary"],
            }
            for name, stage in item.pop("stages").items()
        }
        mapped = map_harp_candidates([item], 60)
        self.assertEqual(mapped[0]["stages"]["hook"]["text"], "Pernyataan mengejutkan")
        self.assertEqual(mapped[0]["rule_score"], 8.4)

    def test_rejects_missing_harp_stage(self):
        item = candidate()
        del item["stages"]["payoff"]
        with self.assertRaisesRegex(ValueError, "payoff"):
            validate_harp_candidate(item, 60)

    def test_rejects_hook_longer_than_three_seconds(self):
        item = candidate()
        item["stages"]["hook"]["end_seconds"] = 13.5
        with self.assertRaisesRegex(ValueError, "hook"):
            validate_harp_candidate(item, 60)

    def test_rejects_reveal_outside_harp_window(self):
        item = candidate()
        item["stages"]["reveal"]["start_seconds"] = 20.0
        with self.assertRaisesRegex(ValueError, "reveal"):
            validate_harp_candidate(item, 60)

    def test_rejects_clip_outside_source(self):
        item = candidate()
        item["end_seconds"] = 65.0
        with self.assertRaisesRegex(ValueError, "source duration"):
            validate_harp_candidate(item, 60)

    def test_rejects_missing_sentence_boundary(self):
        item = candidate()
        item["stages"]["attention"]["sentence_boundary"] = False
        with self.assertRaisesRegex(ValueError, "sentence boundary"):
            validate_harp_candidate(item, 60)


if __name__ == "__main__":
    unittest.main()
