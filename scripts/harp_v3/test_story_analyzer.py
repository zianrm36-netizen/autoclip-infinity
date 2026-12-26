#!/usr/bin/env python3
"""Unit + integration tests for story_analyzer v3.5 (M4.5)."""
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
from srt_parser import parse_srt, timestamp_to_seconds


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
    def test_product_review_language_generates_complete_story_sequence(self):
        segments = [
            {"index": 1, "start": 0.0, "end": 4.0, "duration": 4.0,
             "text": "Kali ini kita bandingkan tiga kamera Kodak."},
            {"index": 2, "start": 8.0, "end": 12.0, "duration": 4.0,
             "text": "Apa perbedaan kualitas foto dan video dari masing-masing kamera?"},
            {"index": 3, "start": 35.0, "end": 39.0, "duration": 4.0,
             "text": "Kita coba fitur zoom dan mode malam untuk melihat hasil fotonya."},
            {"index": 4, "start": 75.0, "end": 79.0, "duration": 4.0,
             "text": "Menurut saya, kamera ini paling worth it dan jadi rekomendasi."},
        ]
        candidates = sa.analyze_segments(segments)
        candidates, rejected = sa.validate_candidates(candidates, 216.8)
        sequences = sa.build_story_sequences(candidates)
        categories = {item["category"] for item in candidates}
        self.assertEqual(rejected, [])
        self.assertTrue({"HOOK", "ATTENTION", "REVEAL", "PAYOFF"}.issubset(categories))
        self.assertTrue(any(item["sequence_complete"] for item in sequences))

    def test_real_kodak_review_excerpt_builds_complete_story_sequence(self):
        # Representative, verbatim segments from the approved Kodak source transcript.
        segments = [
            {"index": 3, "start": 6.24, "end": 11.06, "duration": 4.82,
             "text": "10 orang yang ada di belakang akan menentukan kamera Kodak Fix Pro mana yang hasil fotonya paling vintage"},
            {"index": 5, "start": 15.92, "end": 20.90, "duration": 4.98,
             "text": "Tapi itu menurut pendapat gue, mereka akan lihat hasil fotonya dan menentukan mana yang paling bisa menghasilkan foto vintage"},
            {"index": 9, "start": 31.70, "end": 33.26, "duration": 1.56,
             "text": "Ini hasil fotonya ya, kita lihat ya"},
            {"index": 14, "start": 40.82, "end": 44.62, "duration": 3.80,
             "text": "Menurut gue yang gedung lagi"},
        ]
        candidates = sa.analyze_segments(segments)
        candidates, rejected = sa.validate_candidates(candidates, 216.8)
        sequences = sa.build_story_sequences(candidates)
        categories = {item["category"] for item in candidates}
        self.assertEqual(rejected, [])
        self.assertTrue({"HOOK", "ATTENTION", "REVEAL", "PAYOFF"}.issubset(categories))
        self.assertTrue(any(item["sequence_complete"] for item in sequences))

    def test_product_review_keywords_are_not_confined_to_automotive_niche(self):
        score, phrases, keywords = sa.score_segment(
            "fitur kamera, kualitas lensa, dan resolusi video", "REVEAL"
        )
        self.assertGreaterEqual(score, sa.MIN_SCORE)
        self.assertTrue({"kamera", "lensa", "resolusi", "video"}.intersection(keywords))

    def test_empty_input(self):
        self.assertEqual(sa.analyze_segments([]), [])

    def test_single_qualifying_segment(self):
        segs = [{"index": 1, "start": 0.0, "end": 2.0, "duration": 2.0,
                 "text": "hasil akhirnya keren banget"}]
        result = sa.analyze_segments(segs)
        payoff = [c for c in result if c["category"] == "PAYOFF"]
        self.assertGreater(len(payoff), 0)

    def test_merge_close_segments(self):
        segs = [
            {"index": 1, "start": 0.0, "end": 2.0, "duration": 2.0,
             "text": "hasil akhirnya"},
            {"index": 2, "start": 3.0, "end": 5.0, "duration": 2.0,
             "text": "kinclong glossy"},
        ]
        result = sa.analyze_segments(segs)
        payoff = [c for c in result if c["category"] == "PAYOFF"]
        self.assertEqual(len(payoff), 1)
        self.assertEqual(len(payoff[0]["subtitle_indices"]), 2)

    def test_split_by_gap(self):
        segs = [
            {"index": 1, "start": 0.0, "end": 2.0, "duration": 2.0,
             "text": "hasil akhirnya"},
            {"index": 2, "start": 10.0, "end": 12.0, "duration": 2.0,
             "text": "hasil akhirnya"},
        ]
        result = sa.analyze_segments(segs)
        payoff = [c for c in result if c["category"] == "PAYOFF"]
        self.assertEqual(len(payoff), 2)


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

    def test_complete_sequence(self):
        cands = [
            self._mk("HOOK", 0),
            self._mk("ATTENTION", 10),
            self._mk("REVEAL", 50),
            self._mk("PAYOFF", 100),
        ]
        seqs = sa.build_story_sequences(cands)
        self.assertGreater(len(seqs), 0)
        self.assertTrue(seqs[0]["sequence_complete"])

    def test_prefers_complete_path_over_greedy_high_score_reveal(self):
        hook = self._mk("HOOK", 0)
        attention = self._mk("ATTENTION", 10)
        greedy_reveal = self._mk("REVEAL", 100)
        greedy_reveal["rule_score"] = 100
        viable_reveal = self._mk("REVEAL", 600)
        viable_reveal["rule_score"] = 45
        payoff = self._mk("PAYOFF", 1190)
        payoff["rule_score"] = 50

        seqs = sa.build_story_sequences([
            hook, attention, greedy_reveal, viable_reveal, payoff
        ])

        self.assertEqual(len(seqs), 1)
        self.assertTrue(seqs[0]["sequence_complete"])
        self.assertEqual(
            seqs[0]["stages"]["REVEAL"]["start_seconds"], 600
        )
        self.assertEqual(
            seqs[0]["stages"]["PAYOFF"]["start_seconds"], 1190
        )
        self.assertIn("sequence_score", seqs[0])

    def test_sequence_order_is_chronological(self):
        cands = [
            self._mk("HOOK", 0),
            self._mk("ATTENTION", 10),
            self._mk("REVEAL", 50),
            self._mk("PAYOFF", 100),
        ]
        seq = sa.build_story_sequences(cands)[0]
        starts = [item["start_seconds"] for item in seq["stages"].values()]
        self.assertEqual(starts, sorted(starts))


class TestMainIntegration(unittest.TestCase):
    def test_main_produces_valid_report(self):
        with tempfile.TemporaryDirectory() as td:
            srt = Path(td) / "test.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:03,000\n"
                "Kalian gak salah denger, ini cerita gue.\n\n"
                "2\n00:00:04,000 --> 00:00:07,000\n"
                "Awalnya motor ini rusak parah.\n\n"
                "3\n00:00:08,000 --> 00:00:11,000\n"
                "Tahapan pertama proses pengecatan.\n\n"
                "4\n00:00:12,000 --> 00:00:15,000\n"
                "Untuk hasil akhirnya, keren banget.\n"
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
            self.assertEqual(data["analyzer_version"], "3.5")
            self.assertEqual(data["segment_count"], 4)
            self.assertGreater(data["candidate_count"], 0)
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
            self.assertEqual(data["analyzer_version"], "3.4")
            self.assertGreaterEqual(data["candidate_count"], 15)
            for cat in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF", "CTA"):
                self.assertGreaterEqual(
                    data["category_summary"].get(cat, 0), 1,
                    f"category {cat} is empty",
                )
            self.assertGreaterEqual(data["sequence_count"], 2)
