import sys
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from story_analyzer import score_segment
from structured_analyzer import analyze_structured_candidates
from quality_gate import validate_candidates


def source_segments(reveal_start=14.0, payoff_start=29.0, payoff_end=31.0,
                    hook_text="Kali ini kita bandingkan hasil restorasi ini.",
                    attention_gap=1.0):
    hook = {"index": 1, "start": 0.0, "end": 2.0, "text": hook_text}
    proposed = [
        (2.5, 5.0, "Tapi kondisinya masih rusak."),
        (5.0 + attention_gap, 9.0 + attention_gap, "Apa yang sebenarnya terjadi?"),
        (9.0 + attention_gap, reveal_start - 1.0,
         "Kita belum tahu bagaimana hasil akhirnya."),
    ]
    attention = []
    for index, (start, end, text) in enumerate(proposed, 2):
        end = min(end, reveal_start - 0.1)
        if start < reveal_start and end > start:
            attention.append({
                "index": index, "start": start, "end": end, "text": text,
            })
    reveal = {"index": 5, "start": reveal_start, "end": reveal_start + 2.0,
              "text": "Inilah hasil pengecatan motor."}
    payoff = {"index": 6, "start": payoff_start, "end": payoff_end,
              "text": "Hasil akhirnya keren banget."}
    return [hook, *attention, reveal, payoff]

class StructuredHarpTests(unittest.TestCase):
    def test_complete_story_uses_independent_stage_scores_and_weights(self):
        candidates = analyze_structured_candidates(source_segments(), score_segment)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        candidate = harp[0]
        self.assertEqual(candidate["start"], candidate["segmen"]["hook"]["start"])
        self.assertGreaterEqual(candidate["segmen"]["hook"]["skor"], 6)
        self.assertGreaterEqual(candidate["segmen"]["attention"]["skor"], 6)
        self.assertGreaterEqual(candidate["segmen"]["reveal"]["skor"], 6)
        self.assertGreaterEqual(candidate["segmen"]["payoff"]["skor"], 6)
        expected = (
            candidate["segmen"]["hook"]["skor"] * 0.35
            + candidate["segmen"]["payoff"]["skor"] * 0.30
            + candidate["segmen"]["reveal"]["skor"] * 0.20
            + candidate["segmen"]["attention"]["skor"] * 0.15
            + (0.5 if candidate["loop"] else 0)
        )
        self.assertAlmostEqual(candidate["skor_harp"], min(10, round(expected, 1)), delta=0.2)

    def test_hook_payoff_loop_adds_half_point_bonus(self):
        candidates = analyze_structured_candidates(
            source_segments(hook_text="Kali ini kita bandingkan hasil akhirnya."),
            score_segment,
        )
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        candidate = harp[0]
        self.assertTrue(candidate["loop"])
        base = (
            candidate["segmen"]["hook"]["skor"] * 0.35
            + candidate["segmen"]["payoff"]["skor"] * 0.30
            + candidate["segmen"]["reveal"]["skor"] * 0.20
            + candidate["segmen"]["attention"]["skor"] * 0.15
        )
        self.assertAlmostEqual(candidate["skor_harp"], min(10, round(base + 0.5, 1)), delta=0.1)

    def test_payoff_is_never_cut_even_when_total_exceeds_60_seconds(self):
        segments = source_segments(reveal_start=40.0, payoff_start=59.0, payoff_end=61.0)
        candidates = analyze_structured_candidates(segments, score_segment)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        candidate = harp[0]
        self.assertEqual(candidate["end"], candidate["segmen"]["payoff"]["end"] + 0.5)
        self.assertIn("duration_outside_25_60_seconds", candidate["alasan_gugur"])
        self.assertNotIn("payoff_not_at_sentence_boundary", candidate["alasan_gugur"])

    def test_later_hook_can_reframe_long_clip_without_cutting_payoff(self):
        segments = [
            {"index": 1, "start": 0.0, "end": 2.0,
             "text": "Kali ini kita bandingkan hasil restorasi ini."},
            {"index": 2, "start": 2.5, "end": 10.0,
             "text": "Tapi kondisinya masih rusak dan kita belum tahu hasil akhirnya."},
            {"index": 3, "start": 10.5, "end": 19.0,
             "text": "Apa yang akan berubah setelah proses ini dilakukan?"},
            {"index": 4, "start": 20.0, "end": 22.0,
             "text": "Gak nyangka, ternyata hasilnya jauh berbeda."},
            {"index": 5, "start": 22.5, "end": 30.0,
             "text": "Tapi kondisinya masih rusak, kita belum tahu apakah hasilnya akan bagus."},
            {"index": 6, "start": 30.5, "end": 39.0,
             "text": "Apa yang akan terjadi setelah tahap terakhir?"},
            {"index": 7, "start": 40.0, "end": 42.0,
             "text": "Inilah hasil pengecatan motor."},
            {"index": 8, "start": 59.0, "end": 60.0,
             "text": "Hasil akhirnya keren banget."},
        ]
        candidates = analyze_structured_candidates(segments, score_segment)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        early = [item for item in harp if item["start"] == 0.0]
        later = [item for item in harp if item["start"] == 20.0]
        self.assertTrue(early)
        self.assertTrue(later)
        self.assertIn("duration_outside_25_60_seconds", early[0]["alasan_gugur"])
        self.assertTrue(later[0]["harp_eligible"])
        self.assertEqual(later[0]["end"], later[0]["segmen"]["payoff"]["end"] + 0.5)

    def test_hook_below_six_is_always_rejected_by_quality_gate(self):
        def weak_hook_scorer(text, category):
            if category == "HOOK":
                return 20, [], []
            return score_segment(text, category)
        candidates = analyze_structured_candidates(source_segments(), weak_hook_scorer)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        self.assertTrue(all(item["segmen"]["hook"]["skor"] < 6 for item in harp))
        accepted, rejected = validate_candidates(harp, 31.0)
        self.assertEqual(accepted, [])
        self.assertTrue(all("hook_score_below_6" in item["reason"] for item in rejected))

    def test_reveal_outside_40_to_75_percent_is_explicitly_marked(self):
        candidates = analyze_structured_candidates(
            source_segments(reveal_start=5.0), score_segment
        )
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        candidates_with_reveal = [
            item for item in harp if item["segmen"]["reveal"]["start"] is not None
        ]
        self.assertTrue(candidates_with_reveal)
        self.assertTrue(all(
            "reveal_outside_40_75_percent" in item["alasan_gugur"]
            for item in candidates_with_reveal
        ))
        self.assertTrue(all(not item["harp_eligible"] for item in harp))
        accepted, rejected = validate_candidates(harp, 31.0)
        self.assertEqual(accepted, [])
        self.assertTrue(any("reveal_outside_40_75_percent" in item["reason"] for item in rejected))

    def test_attention_dead_gap_over_two_seconds_is_rejected(self):
        candidates = analyze_structured_candidates(
            source_segments(attention_gap=3.5), score_segment
        )
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        self.assertTrue(any(
            "attention_dead_gap_over_2_seconds" in item["alasan_gugur"]
            for item in harp
        ))

    def test_all_rejected_candidates_keep_their_reason(self):
        candidates = analyze_structured_candidates(
            source_segments(reveal_start=5.0), score_segment
        )
        accepted, rejected = validate_candidates(candidates, 31.0)
        self.assertEqual(accepted, [])
        self.assertTrue(rejected)
        self.assertTrue(all(
            item["candidate"]["alasan_gugur"]
            for item in rejected
            if isinstance(item.get("candidate"), dict)
        ))

    def test_incomplete_harp_candidates_are_retained_with_reasons(self):
        segments = source_segments()[:-1]
        candidates = analyze_structured_candidates(segments, score_segment)
        incomplete = [
            item for item in candidates
            if item["tipe"] == "harp"
            and "missing_payoff_segment" in item["alasan_gugur"]
        ]
        self.assertTrue(incomplete)
        self.assertEqual(incomplete[0]["segmen"]["payoff"]["teks"], "")
        self.assertIn("missing_payoff_segment", incomplete[0]["alasan_gugur"])
        accepted, rejected = validate_candidates(incomplete, 16.0)
        self.assertEqual(accepted, [])
        self.assertTrue(rejected)
        self.assertIn("missing_payoff_segment", rejected[0]["candidate"]["alasan_gugur"])

    def test_emotional_moment_is_not_forced_to_have_reveal_or_payoff(self):
        segments = [
            {"index": 1, "start": 0.0, "end": 2.0,
             "text": "Gila, ngakak banget!"},
            {"index": 2, "start": 2.5, "end": 9.0,
             "text": "Ini kejadian yang tidak pernah gue duga."},
            {"index": 3, "start": 10.0, "end": 20.0,
             "text": "Semua orang masih melihat kejadian itu."},
            {"index": 4, "start": 26.0, "end": 29.0,
             "text": "Kita masih ingat kejadian itu."},
        ]
        candidates = analyze_structured_candidates(segments, score_segment)
        moments = [item for item in candidates if item["tipe"] == "moment"]
        self.assertTrue(moments)
        self.assertTrue(moments[0]["harp_eligible"])
        accepted, rejected = validate_candidates(moments, 29.0)
        self.assertEqual(accepted, moments)
        self.assertEqual(rejected, [])
        self.assertIsNotNone(moments[0]["emosi"])
        self.assertEqual(moments[0]["segmen"]["reveal"]["teks"], "")
        self.assertEqual(moments[0]["segmen"]["payoff"]["teks"], "")


if __name__ == "__main__":
    unittest.main()
