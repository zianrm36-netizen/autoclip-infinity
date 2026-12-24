#!/usr/bin/env python3
"""Tests for cloud renderer (M5.2)."""
from __future__ import annotations

import subprocess
import sys
import json
import shutil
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


class TestSubtitleBurnIn(unittest.TestCase):
    def test_command_applies_source_timeline_offset_and_resets_clip_pts(self):
        subtitle = Path("/tmp/subtitles with spaces.srt")
        cmd = R.build_ffmpeg_command(
            Path("source.mp4"), 42.5, 55.0, Path("clip.mp4"),
            subtitle_path=subtitle,
        )
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("subtitles=filename=", vf)
        self.assertIn("setpts=PTS+42.500/TB", vf)
        self.assertIn("setpts=PTS-42.500/TB", vf)
        self.assertIn("FontSize=18", vf)
        self.assertEqual(cmd[cmd.index("-t") + 1], "12.500")

    def test_filter_path_escapes_filtergraph_delimiters(self):
        escaped = R._escape_filter_path(Path("/tmp/a:b,c[d]e\\\\f.srt"))
        slash = chr(92)
        self.assertIn(slash + ":", escaped)
        self.assertIn(slash + ",", escaped)
        self.assertIn(slash + "[", escaped)
        self.assertIn(slash + "]", escaped)
        self.assertIn(slash + slash, escaped)

    def test_render_clip_fails_closed_when_subtitle_file_missing(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.srt"
            ok, error = R.render_clip(
                Path("video.mp4"), 10, 15, Path(td) / "clip.mp4",
                subtitle_path=missing,
            )
            self.assertFalse(ok)
            self.assertIn("subtitle file not found", error)

    def test_render_clip_passes_subtitle_to_ffmpeg(self):
        with tempfile.TemporaryDirectory() as td:
            subtitle = Path(td) / "captions.srt"
            subtitle.write_text("1\\n00:00:00,000 --> 00:00:02,000\\nHello\\n")
            with patch.object(R.subprocess, "run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, error = R.render_clip(
                    Path("video.mp4"), 10, 12, Path(td) / "clip.mp4",
                    subtitle_path=subtitle,
                )
                self.assertTrue(ok)
                self.assertEqual(error, "")
                cmd = run.call_args.args[0]
                self.assertIn("subtitles=filename=", cmd[cmd.index("-vf") + 1])

    def test_render_all_marks_and_forwards_subtitle_path(self):
        with tempfile.TemporaryDirectory() as td:
            subtitle = Path(td) / "captions.srt"
            subtitle.write_text("captions")
            with patch.object(R, "render_clip", return_value=(True, "")) as render:
                results = R.render_all(
                    Path("video.mp4"), [mk_cand("HOOK", 10, 13)],
                    Path(td) / "clips", subtitle_path=subtitle,
                )
            self.assertTrue(results[0]["subtitles_burned_in"])
            self.assertEqual(render.call_args.kwargs["subtitle_path"], subtitle)


class TestSubtitleFfmpegIntegration(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_synthetic_video_renders_vertical_with_burned_subtitles(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "synthetic.mp4"
            subtitle = root / "captions.srt"
            output = root / "clips" / "clip.mp4"
            subtitle.write_text(
                "1\\n00:00:02,500 --> 00:00:05,500\\nSUBTITLE SYNC CHECK\\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                    "-t", "8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(source),
                ],
                check=True, capture_output=True, text=True, timeout=60,
            )

            ok, error = R.render_clip(
                source, 2.0, 6.5, output, subtitle_path=subtitle,
            )
            self.assertTrue(ok, error)
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_type,width,height", "-show_entries",
                    "format=duration", "-of", "json", str(output),
                ],
                check=True, capture_output=True, text=True, timeout=30,
            )
            metadata = json.loads(probe.stdout)
            video = next(s for s in metadata["streams"] if s["codec_type"] == "video")
            audio = next(s for s in metadata["streams"] if s["codec_type"] == "audio")
            self.assertEqual((video["width"], video["height"]), (720, 1280))
            self.assertEqual(audio["codec_type"], "audio")
            self.assertAlmostEqual(float(metadata["format"]["duration"]), 4.5, delta=0.25)
