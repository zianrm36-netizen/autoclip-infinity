#!/usr/bin/env python3
"""Tests for cloud renderer (M5.2)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import renderer as R


def mk_cand(cat, start, end, score=30):
    return {
        "category": cat,
        "start_seconds": start,
        "end_seconds": end,
        "rule_score": score,
        "evidence": f"text {cat} {start}",
    }


class TestSelectClips(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(R.select_clips([]), [])

    def test_single(self):
        c = mk_cand("HOOK", 10, 12)
        result = R.select_clips([c])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["category"], "HOOK")

    def test_output_is_chronological(self):
        cands = [
            mk_cand("A", 10, 12, score=20),
            mk_cand("B", 100, 102, score=50),
            mk_cand("C", 200, 202, score=35),
        ]
        result = R.select_clips(cands)
        self.assertEqual([c["category"] for c in result], ["A", "B", "C"])

    def test_gap_dedupe(self):
        cands = [
            mk_cand("A", 10, 12, score=50),
            mk_cand("B", 20, 22, score=40),
            mk_cand("C", 100, 102, score=30),
        ]
        result = R.select_clips(cands)
        self.assertEqual(len(result), 2)
        self.assertEqual({c["category"] for c in result}, {"A", "C"})

    def test_max_clips_cutoff(self):
        cands = [mk_cand(f"C{i}", i * 100, i * 100 + 2, score=100 - i) for i in range(10)]
        result = R.select_clips(cands, max_clips=3)
        self.assertEqual(len(result), 3)

    def test_invalid_skipped(self):
        cands = [
            {"category": "X"},
            mk_cand("A", 10, 12),
            {"category": "Y", "start_seconds": 20, "end_seconds": 15},
        ]
        result = R.select_clips(cands)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["category"], "A")


class TestBuildCommand(unittest.TestCase):
    def test_structure(self):
        cmd = R.build_ffmpeg_command(Path("video.mp4"), 10.5, 13.0, Path("out.mp4"))
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("-y", cmd)
        idx_ss = cmd.index("-ss")
        self.assertEqual(cmd[idx_ss + 1], "10.500")
        idx_t = cmd.index("-t")
        self.assertEqual(cmd[idx_t + 1], "2.500")
        self.assertEqual(cmd[-1], "out.mp4")

    def test_zero_duration_min(self):
        cmd = R.build_ffmpeg_command(Path("v.mp4"), 10, 10, Path("o.mp4"))
        idx_t = cmd.index("-t")
        self.assertEqual(cmd[idx_t + 1], "0.100")

    def test_custom_filter(self):
        cmd = R.build_ffmpeg_command(
            Path("v.mp4"), 10, 12, Path("o.mp4"), video_filter="scale=1280:720"
        )
        idx_vf = cmd.index("-vf")
        self.assertEqual(cmd[idx_vf + 1], "scale=1280:720")


class TestSubtitleSupport(unittest.TestCase):
    def test_write_clip_srt_clips_and_offsets_cues(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.srt"
            output = root / "clip.srt"
            source.write_text(
                "1\\n00:00:01,000 --> 00:00:04,000\\nBefore clip\\n\\n"
                "2\\n00:00:05,000 --> 00:00:09,000\\nInside clip\\n\\n"
                "3\\n00:00:09,500 --> 00:00:12,000\\nAfter clip\\n",
                encoding="utf-8",
            )
            count = R.write_clip_srt(source, 6.0, 10.0, output)
            self.assertEqual(count, 2)
            result = output.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:03,000", result)
            self.assertIn("00:00:03,500 --> 00:00:04,000", result)
            self.assertNotIn("Before clip", result)
            self.assertNotIn("After clip", result)

    def test_write_clip_srt_empty_window(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.srt"
            output = root / "clip.srt"
            source.write_text("1\\n00:00:01,000 --> 00:00:02,000\\nHello\\n", encoding="utf-8")
            self.assertEqual(R.write_clip_srt(source, 10.0, 12.0, output), 0)
            self.assertEqual(output.read_text(encoding="utf-8"), "")

    def test_build_command_burns_subtitles(self):
        cmd = R.build_ffmpeg_command(
            Path("video.mp4"), 10, 13, Path("out.mp4"),
            subtitles_path=Path("clip.srt"),
        )
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("subtitles=", vf)
        self.assertIn("force_style=", vf)
        self.assertIn("clip.srt", vf)

    def test_render_all_prepares_clip_relative_subtitles(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.srt"
            source.write_text(
                "1\\n00:00:10,000 --> 00:00:13,000\\nA subtitle cue\\n",
                encoding="utf-8",
            )
            candidates = [mk_cand("HOOK", 10, 13)]
            with patch.object(R, "render_clip", return_value=(True, "")) as render:
                results = R.render_all(
                    root / "video.mp4", candidates, root / "out",
                    transcript_srt_path=source,
                )
            self.assertTrue(results[0]["ok"])
            self.assertTrue(results[0]["subtitles_burned"])
            self.assertEqual(results[0]["subtitle_cue_count"], 1)
            self.assertIsNotNone(render.call_args.kwargs["subtitles_path"])


class TestRenderClip(unittest.TestCase):
    def test_success(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertTrue(ok)
                self.assertEqual(err, "")
                self.assertTrue(out.parent.exists())

    def test_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.return_value = MagicMock(returncode=1, stderr="ffmpeg exploded")
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertFalse(ok)
                self.assertIn("ffmpeg exploded", err)

    def test_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.side_effect = subprocess.TimeoutExpired("ffmpeg", 300)
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertFalse(ok)
                self.assertIn("timeout", err)

    def test_ffmpeg_missing(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.side_effect = FileNotFoundError("ffmpeg not installed")
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertFalse(ok)
                self.assertIn("ffmpeg not found", err)

    def test_creates_nested_parent_dir(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "a" / "b" / "c" / "clip.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, _ = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertTrue(ok)
                self.assertTrue(out.parent.exists())


class TestRenderAll(unittest.TestCase):
    def test_empty_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            results = R.render_all(Path("v.mp4"), [], Path(td))
            self.assertEqual(results, [])

    def test_single_success(self):
        with tempfile.TemporaryDirectory() as td:
            cands = [mk_cand("HOOK", 12.5, 15.0, score=40)]
            with patch.object(R, "render_clip", return_value=(True, "")) as rc:
                results = R.render_all(Path("v.mp4"), cands, Path(td))
                self.assertEqual(len(results), 1)
                r = results[0]
                self.assertTrue(r["ok"])
                self.assertEqual(r["category"], "HOOK")
                self.assertEqual(r["filename"], "HOOK_01_12s.mp4")
                self.assertEqual(r["start_seconds"], 12.5)
                rc.assert_called_once()

    def test_single_failure(self):
        with tempfile.TemporaryDirectory() as td:
            cands = [mk_cand("REVEAL", 100, 103)]
            with patch.object(R, "render_clip", return_value=(False, "codec issue")):
                results = R.render_all(Path("v.mp4"), cands, Path(td))
                self.assertEqual(len(results), 1)
                self.assertFalse(results[0]["ok"])
                self.assertIn("codec", results[0]["error"])

    def test_chronological_order_and_numbering(self):
        with tempfile.TemporaryDirectory() as td:
            cands = [
                mk_cand("PAYOFF", 200, 203, score=50),
                mk_cand("HOOK", 10, 12, score=30),
                mk_cand("REVEAL", 100, 103, score=40),
            ]
            with patch.object(R, "render_clip", return_value=(True, "")):
                results = R.render_all(Path("v.mp4"), cands, Path(td))
                cats = [r["category"] for r in results]
                self.assertEqual(cats, ["HOOK", "REVEAL", "PAYOFF"])
                filenames = [r["filename"] for r in results]
                self.assertEqual(filenames[0], "HOOK_01_10s.mp4")
                self.assertEqual(filenames[1], "REVEAL_02_100s.mp4")
                self.assertEqual(filenames[2], "PAYOFF_03_200s.mp4")

    def test_max_clips_respected(self):
        with tempfile.TemporaryDirectory() as td:
            cands = [mk_cand(f"C{i}", i * 100, i * 100 + 2, score=100 - i) for i in range(8)]
            with patch.object(R, "render_clip", return_value=(True, "")):
                results = R.render_all(Path("v.mp4"), cands, Path(td), max_clips=3)
                self.assertEqual(len(results), 3)

    def test_output_dir_created(self):
        with tempfile.TemporaryDirectory() as td:
            nested = Path(td) / "new" / "subdir"
            cands = [mk_cand("A", 10, 12)]
            with patch.object(R, "render_clip", return_value=(True, "")):
                R.render_all(Path("v.mp4"), cands, nested)
                self.assertTrue(nested.exists())
