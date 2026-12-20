#!/usr/bin/env python3
"""Tests for analyze_only + render_only (M9.1)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import full_pipeline as FP

SAMPLE_SRT = """1
00:00:00,000 --> 00:00:03,000
Kalian gak salah denger, ini cerita gue.

2
00:00:04,000 --> 00:00:07,000
Awalnya motor ini rusak parah.

3
00:00:08,000 --> 00:00:11,000
Tahapan pertama proses pengecatan.

4
00:00:12,000 --> 00:00:15,000
Untuk hasil akhirnya, keren banget.

5
00:00:16,000 --> 00:00:19,000
Jangan lupa subscribe ya
"""


def make_srt(td, content=SAMPLE_SRT, name="t.srt"):
    p = td / name
    p.write_text(content)
    return p


def make_video(td, name="v.mp4"):
    p = td / name
    p.write_bytes(b"fake video bytes")
    return p


def fake_verify(before=3, after=2, ai_verified=True, provider="groq"):
    return {
        "ai_verified": ai_verified,
        "ai_provider_used": provider if ai_verified else None,
        "ai_confidence_threshold": 7,
        "candidates_before": before,
        "candidates_after": after,
        "verified_candidates": [
            {"category": "HOOK", "start_seconds": float(i), "end_seconds": float(i + 2),
             "rule_score": 35, "evidence": f"e{i}", "ai_verified": True,
             "ai_confidence": 9, "ai_reason": "ok"}
            for i in range(after)
        ],
        "rejected_candidates": [],
        "fallback_reason": None if ai_verified else "test_fallback",
    }


def fake_render(oks):
    return [
        {"index": i + 1, "category": "HOOK",
         "start_seconds": float(i + 1), "end_seconds": float(i + 3),
         "duration_seconds": 2.0, "filename": f"HOOK_{i+1:02d}_{i+1}s.mp4",
         "output_path": f"/tmp/c{i}.mp4", "rule_score": 35,
         "evidence": f"e{i}", "ok": ok, "error": "" if ok else "boom"}
        for i, ok in enumerate(oks)
    ]


class TestAnalyzeOnly(unittest.TestCase):
    def test_video_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            r = FP.analyze_only(td_p / "missing.mp4", make_srt(td_p), td_p / "out")
            self.assertEqual(r["status"], "failed")
            self.assertEqual(r["mode"], "analyze")
            self.assertTrue(any("video not found" in e for e in r["errors"]))

    def test_srt_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            r = FP.analyze_only(make_video(td_p), td_p / "missing.srt", td_p / "out")
            self.assertEqual(r["status"], "failed")

    def test_happy_path_no_router(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            r = FP.analyze_only(
                make_video(td_p), make_srt(td_p), td_p / "out", router=None,
                job_id="ANL-001",
            )
            self.assertEqual(r["status"], "completed")
            self.assertEqual(r["mode"], "analyze")
            self.assertEqual(r["job_id"], "ANL-001")
            self.assertFalse(r["ai_verified"])
            self.assertEqual(r["fallback_reason"], "no_router_provided")
            self.assertIn("candidates", r["counts"])
            self.assertGreater(r["counts"]["candidates"], 0)
            out = td_p / "out"
            self.assertTrue((out / "story_candidates.json").exists())
            self.assertTrue((out / "verified_candidates.json").exists())
            self.assertTrue((out / "pipeline_report.json").exists())
            # No render step
            self.assertNotIn("clips_rendered", r["counts"])
            self.assertFalse((out / "clips").exists())

    def test_happy_path_with_router(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            with patch.object(FP, "verify_candidates", return_value=fake_verify()):
                r = FP.analyze_only(
                    make_video(td_p), make_srt(td_p), td_p / "out", router=object(),
                )
            self.assertEqual(r["status"], "completed")
            self.assertTrue(r["ai_verified"])
            self.assertEqual(r["ai_provider_used"], "groq")

    def test_zero_verified_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            with patch.object(FP, "verify_candidates", return_value=fake_verify(before=3, after=0)):
                r = FP.analyze_only(
                    make_video(td_p), make_srt(td_p), td_p / "out", router=object(),
                )
            self.assertEqual(r["status"], "completed_no_verified_candidates")

    def test_empty_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            empty_srt = td_p / "e.srt"
            empty_srt.write_text(
                "1\n00:00:00,000 --> 00:00:03,000\nnothing here matches at all\n"
            )
            r = FP.analyze_only(make_video(td_p), empty_srt, td_p / "out")
            self.assertEqual(r["status"], "completed_no_candidates")

    def test_verify_exception_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            with patch.object(FP, "verify_candidates", side_effect=RuntimeError("boom")):
                r = FP.analyze_only(
                    make_video(td_p), make_srt(td_p), td_p / "out", router=object(),
                )
            self.assertFalse(r["ai_verified"])
            self.assertIn("verify_exception", r["fallback_reason"])


class TestRenderOnly(unittest.TestCase):
    def _setup_verified(self, td: Path, n: int = 2) -> Path:
        p = td / "verified_candidates.json"
        p.write_text(json.dumps({
            "ai_verified": True,
            "candidates_after": n,
            "verified_candidates": [
                {"category": "HOOK", "start_seconds": float(i), "end_seconds": float(i + 2),
                 "rule_score": 35, "evidence": f"e{i}"}
                for i in range(n)
            ],
        }))
        return p

    def test_video_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p)
            r = FP.render_only(td_p / "missing.mp4", vc, td_p / "out")
            self.assertEqual(r["status"], "failed")
            self.assertEqual(r["mode"], "render")

    def test_verified_file_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            r = FP.render_only(make_video(td_p), td_p / "missing.json", td_p / "out")
            self.assertEqual(r["status"], "failed")
            self.assertTrue(any("verified candidates not found" in e for e in r["errors"]))

    def test_corrupt_verified_json(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = td_p / "verified_candidates.json"
            vc.write_text("not valid json {{{")
            r = FP.render_only(make_video(td_p), vc, td_p / "out")
            self.assertEqual(r["status"], "failed")
            self.assertTrue(any("parse_error" in e for e in r["errors"]))

    def test_happy_path(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p, n=2)
            with patch.object(FP, "render_all", return_value=fake_render([True, True])):
                r = FP.render_only(make_video(td_p), vc, td_p / "out", job_id="RND-001")
            self.assertEqual(r["status"], "completed")
            self.assertEqual(r["mode"], "render")
            self.assertEqual(r["counts"]["clips_rendered"], 2)
            self.assertEqual(r["counts"]["clips_failed"], 0)
            self.assertTrue((td_p / "out" / "pipeline_report.json").exists())

    def test_partial_failure(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p)
            with patch.object(FP, "render_all", return_value=fake_render([True, False])):
                r = FP.render_only(make_video(td_p), vc, td_p / "out")
            self.assertEqual(r["status"], "completed_partial")

    def test_all_fail(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p)
            with patch.object(FP, "render_all", return_value=fake_render([False, False])):
                r = FP.render_only(make_video(td_p), vc, td_p / "out")
            self.assertEqual(r["status"], "failed_render")

    def test_empty_verified_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p, n=0)
            r = FP.render_only(make_video(td_p), vc, td_p / "out")
            self.assertEqual(r["status"], "completed_no_candidates")

    def test_render_exception(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            vc = self._setup_verified(td_p)
            with patch.object(FP, "render_all", side_effect=RuntimeError("ffmpeg died")):
                r = FP.render_only(make_video(td_p), vc, td_p / "out")
            self.assertEqual(r["status"], "failed")
            self.assertTrue(any("render_error" in e for e in r["errors"]))


if __name__ == "__main__":
    unittest.main()
