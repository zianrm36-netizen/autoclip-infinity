#!/usr/bin/env python3
"""Unit + integration tests for structure-first story_analyzer v4.0."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import story_analyzer as sa
from srt_parser import parse_srt, timestamp_to_seconds\nfrom structured_analyzer import analyze_structured_candidates


class TestSrtParser(unittest.TestCase):
    def test_timestamp_valid(self):
        self.assertAlmostEqual(timestamp_to_seconds("00:00:12,500"), 12.5)
        self.assertAlmostEqual(timestamp_to_seconds("01:23:45,678"), 5025.678)

    def test_timestamp_invalid_format(self):
        with self.assertRaises(ValueError):
            timestamp_to_seconds("not a timestamp")

    def test_timestamp_invalid_bounds(self):
        with self.assertRaises(ValueError):
            timestamp_to_seconds("00:75:00,000")

    def test_parse_srt_basic(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.srt"
            p.write_text(
                "1\n00:00:00,000 --> 00:00:02,500\nHello world\n\n"
                "2\n00:00:03,000 --> 00:00:05,000\nSecond line\n"
            )
            segs = parse_srt(p)
            self.assertEqual(len(segs), 2)
            self.assertEqual(segs[0]["index"], 1)
            self.assertEqual(segs[0]["text"], "Hello world")
            self.assertAlmostEqual(segs[0]["duration"], 2.5)

    def test_parse_srt_skips_malformed_block(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.srt"
            p.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nValid block\n\n"
                "badblock\nno timestamp here\nstill no\n"
            )
            segs = parse_srt(p)
            self.assertEqual(len(segs), 1)


class TestScoring(unittest.TestCase):
    def test_single_phrase_qualifies(self):
        score, phrases, kw = sa.score_segment("ini hasil akhirnya bro", "PAYOFF")
        self.assertIn("hasil akhirnya", phrases)
        self.assertEqual(score, 35)

    def test_two_keywords_qualify(self):
        score, phrases, kw = sa.score_segment("selesai dan keren", "PAYOFF")
        self.assertEqual(len(kw), 2)
        self.assertEqual(score, 24)

    def test_single_keyword_below_threshold(self):
        score, _, kw = sa.score_segment("selesai", "PAYOFF")
        self.assertEqual(score, 12)
        self.assertLess(score, sa.MIN_SCORE)

    def test_generic_kita_lihat_is_not_attention(self):
        score, phrases, keywords = sa.score_segment(
            "Ini hasil fotonya ya, kita lihat ya", "ATTENTION"
        )
        self.assertEqual(score, 0)
        self.assertEqual(phrases, [])
        self.assertEqual(keywords, [])

    def test_no_match_zero(self):
        score, phrases, kw = sa.score_segment("nothing relevant here", "PAYOFF")
        self.assertEqual(score, 0)

    def test_score_capped_at_100(self):
        text = "kinclong glossy mengkilap ganteng sempurna selesai keren mantap berhasil puas"
        score, _, kw = sa.score_segment(text, "PAYOFF")
        self.assertEqual(len(kw), 10)
        self.assertEqual(score, 100)


class TestAnalyzeSegments(unittest.TestCase):
    def _segments(self):
        return [
            {"index": 1, "start": 0.0, "end": 2.0,
             "text": "Kali ini kita bandingkan hasil restorasi ini."},
            {"index": 2, "start": 2.5, "end": 5.0,
             "text": "Tapi kondisinya masih rusak."},
            {"index": 3, "start": 6.0, "end": 9.0,
             "text": "Apa yang sebenarnya terjadi?"},
            {"index": 4, "start": 9.0, "end": 13.0,
             "text": "Kita belum tahu bagaimana hasil akhirnya."},
            {"index": 5, "start": 14.0, "end": 16.0,
             "text": "Inilah hasil pengecatan motor."},
            {"index": 6, "start": 29.0, "end": 31.0,
             "text": "Hasil akhirnya keren banget."},
        ]

    def test_structure_first_analysis_produces_complete_harp(self):
        candidates = sa.analyze_segments(self._segments())
        accepted, rejected = sa.validate_candidates(candidates, 31.0)
        self.assertTrue(accepted)
        candidate = accepted[0]
        self.assertEqual(candidate["tipe"], "harp")
        self.assertEqual(candidate["category"], "HARP")
        self.assertEqual(candidate["start"], candidate["segmen"]["hook"]["start"])
        self.assertEqual(candidate["end"], candidate["segmen"]["payoff"]["end"] + 0.5)
        self.assertGreaterEqual(candidate["segmen"]["hook"]["skor"], 6)
        self.assertGreaterEqual(candidate["segmen"]["payoff"]["skor"], 6)
        self.assertEqual(candidate["reveal_position_ratio"], 0.4444)
        self.assertTrue(candidate["harp_eligible"])

    def test_hook_score_below_six_is_rejected(self):
        def weak_hook(text, category):
            if category == "HOOK":
                return 20, [], []
            return sa.score_segment(text, category)
        candidates = analyze_structured_candidates(self._segments(), weak_hook)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        self.assertTrue(all("hook_score_below_6" in item["alasan_gugur"] for item in harp))

    def test_reveal_outside_40_75_is_marked_not_silently_accepted(self):
        segments = self._segments()
        segments[4]["start"] = 5.0
        segments[4]["end"] = 7.0
        candidates = sa.analyze_segments(segments)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        self.assertTrue(any(
            "reveal_outside_40_75_percent" in item["alasan_gugur"]
            for item in harp
        ))

    def test_payoff_end_always_keeps_half_second_breath(self):
        segments = self._segments()
        segments[-1]["start"] = 59.0
        segments[-1]["end"] = 61.0
        candidates = sa.analyze_segments(segments)
        harp = [item for item in candidates if item["tipe"] == "harp"]
        self.assertTrue(harp)
        self.assertEqual(harp[0]["end"], harp[0]["segmen"]["payoff"]["end"] + 0.5)
        self.assertIn("duration_outside_25_60_seconds", harp[0]["alasan_gugur"])

    def test_empty_input(self):
        self.assertEqual(sa.analyze_segments([]), [])


class TestBuildSequences(unittest.TestCase):
    @staticmethod
    def _mk(cat, start):
        return {
            "category": cat, "start_seconds": start, "end_seconds": start + 2,
            "duration_seconds": 2, "rule_score": 30, "average_score": 30,
            "evidence": f"text {cat}", "matched_phrases": [],
            "matched_keywords": [], "subtitle_indices": [int(start)],
            "confidence": "heuristic",
        }

    def test_no_hook_no_sequence(self):
        cands = [self._mk("ATTENTION", 0)]
        self.assertEqual(sa.build_story_sequences(cands), [])

    def test_legacy_complete_sequence_compatibility(self):
        cands = [
            self._mk("HOOK", 0),
            self._mk("ATTENTION", 10),
            self._mk("REVEAL", 50),
            self._mk("PAYOFF", 100),
        ]
        seqs = sa.build_story_sequences(cands)
        self.assertTrue(seqs)
        self.assertTrue(seqs[0]["sequence_complete"])

    def test_structured_harp_sequence_is_complete(self):
        segmen = {
            key: {"start": index * 5, "end": index * 5 + 2,
                  "teks": key, "skor": 8}
            for index, key in enumerate(("hook", "attention", "reveal", "payoff"))
        }
        candidate = {"tipe": "harp", "segmen": segmen, "skor_harp": 8.2}
        seqs = sa.build_story_sequences([candidate])
        self.assertEqual(len(seqs), 1)
        self.assertTrue(seqs[0]["sequence_complete"])
        self.assertEqual(seqs[0]["tipe"], "harp")


class TestMainIntegration(unittest.TestCase):
    def test_main_produces_valid_report(self):
        with tempfile.TemporaryDirectory() as td:
            srt = Path(td) / "test.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n"
                "Kali ini kita bandingkan hasil restorasi ini.\n\n"
                "2\n00:00:02,500 --> 00:00:05,000\n"
                "Tapi kondisinya masih rusak.\n\n"
                "3\n00:00:06,000 --> 00:00:09,000\n"
                "Apa yang sebenarnya terjadi?\n\n"
                "4\n00:00:09,000 --> 00:00:13,000\n"
                "Kita belum tahu bagaimana hasil akhirnya.\n\n"
                "5\n00:00:14,000 --> 00:00:16,000\n"
                "Inilah hasil pengecatan motor.\n\n"
                "6\n00:00:29,000 --> 00:00:31,000\n"
                "Hasil akhirnya keren banget.\n"
            )
            out = Path(td) / "out.json"
            old_argv = sys.argv
            sys.argv = ["story_analyzer.py", str(srt), "--output", str(out)]
            try:
                sa.main()
            finally:
                sys.argv = old_argv
            self.assertTrue(out.exists())
            data = json.loads(out.read_text())
            self.assertEqual(data["analyzer_version"], "4.0")
            self.assertEqual(data["segment_count"], 6)
            self.assertGreater(data["candidate_count"], 0)
            self.assertTrue(all(item["tipe"] in {"harp", "moment"} for item in data["candidates"]))
            self.assertIn("story_sequences", data)
            self.assertIn("category_summary", data)
            self.assertEqual(data["quality_gate"]["status"], "applied")
            self.assertEqual(data["quality_gate"]["accepted"], data["candidate_count"])


REAL_TRANSCRIPT = Path.home() / "storage/shared/AUTOCLIP/ANALYSIS/transcript.srt"


@unittest.skipUnless(REAL_TRANSCRIPT.exists(), "real transcript not available")
class TestRealTranscript(unittest.TestCase):
    def test_current_analyzer_produces_all_categories(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.json"
            old_argv = sys.argv
            sys.argv = ["story_analyzer.py", str(REAL_TRANSCRIPT), "--output", str(out)]
            try:
                sa.main()
            finally:
                sys.argv = old_argv
            data = json.loads(out.read_text())
            self.assertEqual(data["analyzer_version"], "4.0")
            self.assertTrue(all(item["tipe"] in {"harp", "moment"} for item in data["candidates"]))
            self.assertGreaterEqual(data["quality_gate"]["accepted"], 0)
