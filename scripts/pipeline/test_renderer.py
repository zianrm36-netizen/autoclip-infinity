#!/usr/bin/env python3
"""Tests for cloud renderer (M5.2)."""
from __future__ import annotations

import subprocess
import sys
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

    def test_rejects_non_positive_or_boolean_max_clips(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "max_clips"):
                    R.select_clips([mk_cand("A", 10, 12)], max_clips=value)

    def test_rejects_invalid_min_gap(self):
        for value in (-1, float("nan"), float("inf"), True, "invalid"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "min_gap_seconds"):
                    R.select_clips([mk_cand("A", 10, 12)], min_gap_seconds=value)

    def test_skips_non_finite_and_non_numeric_candidates(self):
        cands = [
            mk_cand("NAN_START", float("nan"), 12),
            mk_cand("INF_END", 10, float("inf")),
            mk_cand("BAD_SCORE", 20, 22, score="not-a-number"),
            mk_cand("VALID", 100, 102, score=50),
        ]
        result = R.select_clips(cands)
        self.assertEqual([item["category"] for item in result], ["VALID"])


class TestDefaultVideoFilter(unittest.TestCase):
    def test_default_filter_preserves_full_frame_without_center_crop(self):
        self.assertIn("force_original_aspect_ratio=decrease", R.DEFAULT_VIDEO_FILTER)
        self.assertIn("pad=720:1280", R.DEFAULT_VIDEO_FILTER)
        self.assertNotIn("crop=720:1280", R.DEFAULT_VIDEO_FILTER)

    def test_default_filter_is_used_by_command(self):
        cmd = R.build_ffmpeg_command(Path("video.mp4"), 0, 2, Path("out.mp4"))
        self.assertEqual(cmd[cmd.index("-vf") + 1], R.DEFAULT_VIDEO_FILTER)

class TestSubtitleHelpers(unittest.TestCase):
    def test_clip_srt_is_trimmed_and_shifted_to_zero(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "clip.srt"
            segments = [
                {"start": 9.0, "end": 12.0, "text": "starts before clip"},
                {"start": 12.5, "end": 14.0, "text": "inside clip"},
                {"start": 20.0, "end": 21.0, "text": "outside clip"},
            ]
            self.assertTrue(R.write_clip_srt(segments, 10.0, 15.0, path))
            content = path.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:02,000", content)
            self.assertIn("00:00:02,500 --> 00:00:04,000", content)
            self.assertIn("starts before clip", content)
            self.assertNotIn("outside clip", content)

    def test_no_overlapping_subtitles_returns_false(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "empty.srt"
            self.assertFalse(R.write_clip_srt(
                [{"start": 20, "end": 22, "text": "later"}], 0, 10, path
            ))
            self.assertFalse(path.exists())

    def test_subtitle_filter_is_optional_and_uses_mobile_style(self):
        plain = R.build_video_filter("scale=720:1280")
        self.assertEqual(plain, "scale=720:1280")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "caption file.srt"
            result = R.build_video_filter("scale=720:1280", path)
            self.assertIn("subtitles=filename=", result)
            self.assertIn("FontSize=18", result)
            self.assertIn("Alignment=2", result)
            self.assertIn("MarginV=100", result)

    def test_command_includes_subtitle_filter_when_path_provided(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "clip.srt"
            cmd = R.build_ffmpeg_command(
                Path("video.mp4"), 0, 2, Path("out.mp4"), subtitle_path=path
            )
            self.assertIn("subtitles=filename=", cmd[cmd.index("-vf") + 1])
    def test_long_overlay_headlines_wrap_within_portrait_safe_width(self):
        text = R._wrap_overlay_text("Kamera mana hasil foto paling vintage?")
        lines = text.splitlines()
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= 24 for line in lines))
        self.assertEqual(" ".join(lines), "Kamera mana hasil foto paling vintage?")
        with self.assertRaisesRegex(ValueError, "wrap width"):
            R._wrap_overlay_text("headline", max_chars=4)

    def test_overlay_filter_uses_validated_position_and_file_backed_text(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "overlay.txt"
            path.write_text("HOOK TEXT", encoding="utf-8")
            result = R.build_video_filter(
                "scale=720:1280", overlay_text_path=path, text_placement="upper_third"
            )
            self.assertIn("drawtext=textfile=", result)
            self.assertIn("y=h*0.22", result)
            with self.assertRaisesRegex(ValueError, "unsupported text placement"):
                R.build_video_filter("scale=720:1280", overlay_text_path=path, text_placement="unsafe")

    def test_command_includes_ai_overlay(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "overlay.txt"
            cmd = R.build_ffmpeg_command(
                Path("video.mp4"), 0, 2, Path("out.mp4"),
                overlay_text_path=path, text_placement="bottom",
            )
            self.assertIn("drawtext=textfile=", cmd[cmd.index("-vf") + 1])
            self.assertIn("y=h-text_h-150", cmd[cmd.index("-vf") + 1])


class TestAdaptiveStageOverlays(unittest.TestCase):
    def test_timed_overlay_filter_is_limited_to_stage_window(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "reveal.txt"
            path.write_text("HASILNYA TERLIHAT", encoding="utf-8")
            result = R.build_video_filter(
                "scale=720:1280", subtitle_path=path,
                overlay_events=[{
                    "stage": "reveal", "text_path": str(path), "text_placement": "upper_third",
                    "start_seconds": 4.0, "end_seconds": 6.5,
                }],
                subtitle_style="bold",
            )
            self.assertIn("enable='between(t,4.000,6.500)'", result)
            self.assertIn("y=h*0.22", result)
            self.assertIn("Bold=1", result)

    def test_rejects_invalid_timed_overlay_window_and_style(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "overlay.txt"
            path.write_text("TEXT", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "interval"):
                R.build_video_filter(
                    "scale=720:1280",
                    overlay_events=[{
                        "stage": "hook", "text_path": str(path), "text_placement": "top",
                        "start_seconds": 3, "end_seconds": 2,
                    }],
                )
            with self.assertRaisesRegex(ValueError, "subtitle style"):
                R.build_video_filter("scale=720:1280", subtitle_style="model_custom")

    def test_render_all_converts_source_times_to_clip_relative_and_cleans_files(self):
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "clips"
            candidate = mk_cand("HOOK", 10.0, 20.0)
            candidate["visual_context"] = [{"timestamp_seconds": 15.0, "text_regions": []}]
            candidate["overlay_events"] = [{
                "stage": "reveal", "start_seconds": 12.0, "end_seconds": 14.5,
                "on_screen_text": "HASIL AKHIR", "text_placement": "upper_third",
            }]
            captured = {}

            def fake_render(*args):
                events = args[8]
                captured["events"] = events
                captured["text"] = Path(events[0]["text_path"]).read_text(encoding="utf-8")
                captured["exists_during_render"] = Path(events[0]["text_path"]).exists()
                captured["style"] = args[9]
                return True, ""

            with patch.object(R, "render_clip", side_effect=fake_render):
                results = R.render_all(Path("source.mp4"), [candidate], output)
            self.assertTrue(results[0]["ok"])
            self.assertEqual(captured["text"], "HASIL AKHIR")
            self.assertTrue(captured["exists_during_render"])
            self.assertEqual(captured["events"][0]["stage"], "reveal")
            self.assertEqual(captured["events"][0]["start_seconds"], 2.0)
            self.assertEqual(captured["events"][0]["end_seconds"], 4.5)
            self.assertFalse(Path(captured["events"][0]["text_path"]).exists())
            self.assertEqual(captured["style"], "default")


class TestBuildCommand(unittest.TestCase):
    def test_structure(self):
        cmd = R.build_ffmpeg_command(Path("video.mp4"), 10.5, 13.0, Path("out.mp4"))
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("-hide_banner", cmd)
        self.assertIn("-n", cmd)
        self.assertNotIn("-y", cmd)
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
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                    return MagicMock(returncode=0, stderr="")
                return MagicMock(returncode=0, stderr="", stdout='{"streams":[{"codec_type":"video"}]}')

            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertTrue(ok)
                self.assertEqual(err, "")
                self.assertTrue(out.parent.exists())

    def test_rejects_output_without_video_stream(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "audio-only.mp4"
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"nonempty")
                    return MagicMock(returncode=0, stderr="")
                return MagicMock(returncode=0, stderr="", stdout='{"streams":[{"codec_type":"audio"}]}')
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("no video stream", err)
            self.assertFalse(out.exists())
            self.assertEqual(list(Path(td).glob("*.partial.mp4")), [])

    def test_rejects_invalid_probe_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "invalid.mp4"
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"not-really-mp4")
                    return MagicMock(returncode=0, stderr="")
                return MagicMock(returncode=0, stderr="", stdout="not-json")
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("no video stream", err)
            self.assertFalse(out.exists())

    def test_ffprobe_timeout_does_not_publish_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "probe-timeout.mp4"
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                    return MagicMock(returncode=0, stderr="")
                raise subprocess.TimeoutExpired("ffprobe", 30)
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("ffprobe validation timeout", err)
            self.assertFalse(out.exists())

    def test_ffprobe_nonzero_exit_does_not_publish_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "probe-failed.mp4"
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                    return MagicMock(returncode=0, stderr="")
                return MagicMock(returncode=1, stderr="corrupt container")
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("corrupt container", err)
            self.assertFalse(out.exists())

    def test_ffprobe_missing_does_not_publish_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "no-probe.mp4"
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                    return MagicMock(returncode=0, stderr="")
                raise FileNotFoundError("ffprobe missing")
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("ffprobe not found", err)
            self.assertFalse(out.exists())

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "existing.mp4"
            out.write_bytes(b"keep-this-file")
            with patch.object(R.subprocess, "run") as run:
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
                run.assert_not_called()
            self.assertFalse(ok)
            self.assertIn("refusing to overwrite", err)
            self.assertEqual(out.read_bytes(), b"keep-this-file")

    def test_failed_render_cleans_temporary_partial_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "failed.mp4"
            def fake_run(cmd, **kwargs):
                Path(cmd[-1]).write_bytes(b"partial")
                return MagicMock(returncode=1, stderr="render failed")
            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, err = R.render_clip(Path("v.mp4"), 0, 2, out)
            self.assertFalse(ok)
            self.assertIn("render failed", err)
            self.assertFalse(out.exists())
            self.assertEqual(list(Path(td).glob("*.partial.mp4")), [])

    def test_success_without_output_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "missing.mp4"
            with patch.object(R.subprocess, "run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertFalse(ok)
                self.assertIn("output file is missing", err)

    def test_success_with_empty_output_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "empty.mp4"
            with patch.object(R.subprocess, "run", side_effect=lambda cmd, **kwargs: (
                Path(cmd[-1]).touch() or MagicMock(returncode=0, stderr="")
            )):
                ok, err = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertFalse(ok)
                self.assertIn("empty output file", err)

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
            def fake_run(cmd, **kwargs):
                if cmd[0] == "ffmpeg":
                    Path(cmd[-1]).write_bytes(b"fake-mp4")
                    return MagicMock(returncode=0, stderr="")
                return MagicMock(returncode=0, stderr="", stdout='{"streams":[{"codec_type":"video"}]}')

            with patch.object(R.subprocess, "run", side_effect=fake_run):
                ok, _ = R.render_clip(Path("v.mp4"), 10, 13, out)
                self.assertTrue(ok)
                self.assertTrue(out.parent.exists())


class TestRenderAllSubtitles(unittest.TestCase):
    def test_render_all_passes_clip_relative_srt_and_cleans_temp_file(self):
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "clips"
            candidates = [mk_cand("HOOK", 10, 13)]
            segments = [
                {"start": 9, "end": 11, "text": "opening words"},
                {"start": 11.5, "end": 14, "text": "main point"},
            ]
            seen = {}

            def fake_render(video, start, end, out, video_filter, subtitle_path,
                            overlay_text_path=None, text_placement="lower_third",
                            overlay_events=None, subtitle_style="default"):
                self.assertIsNotNone(subtitle_path)
                self.assertTrue(subtitle_path.exists())
                seen["srt"] = subtitle_path.read_text(encoding="utf-8")
                seen["path"] = subtitle_path
                return True, ""

            with patch.object(R, "render_clip", side_effect=fake_render):
                results = R.render_all(
                    Path("source.mp4"), candidates, output,
                    subtitle_segments=segments,
                )
            self.assertTrue(results[0]["ok"])
            self.assertIn("00:00:00,000 --> 00:00:01,000", seen["srt"])
            self.assertIn("00:00:01,500 --> 00:00:03,000", seen["srt"])
            self.assertFalse(seen["path"].exists())
            self.assertEqual(list(output.glob("*.srt")), [])


class TestRenderAll(unittest.TestCase):
    def test_empty_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            results = R.render_all(Path("v.mp4"), [], Path(td))
            self.assertEqual(results, [])

    def test_untrusted_category_cannot_escape_output_directory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            output = root / "clips"
            candidate = mk_cand("../../outside/name", 12, 15)
            with patch.object(R, "render_clip", return_value=(True, "")):
                results = R.render_all(Path("v.mp4"), [candidate], output)
            self.assertEqual(len(results), 1)
            filename = results[0]["filename"]
            self.assertNotIn("/", filename)
            self.assertNotIn("\\\\", filename)
            self.assertTrue(Path(results[0]["output_path"]).parent == output)
            self.assertFalse((root / "outside").exists())

    def test_category_is_bounded_and_has_safe_fallback(self):
        self.assertEqual(R._safe_category("../../"), "MISC")
        self.assertEqual(R._safe_category("A" * 100), "A" * 40)
        self.assertEqual(R._safe_category("HOOK / PAYOFF"), "HOOK_PAYOFF")

    def test_existing_burned_in_captions_suppress_ai_overlays_but_keep_subtitles(self):
        with tempfile.TemporaryDirectory() as td:
            candidate = mk_cand("HOOK", 10.0, 20.0)
            candidate["visual_context"] = [{
                "timestamp_seconds": 15.0,
                "text_regions": [
                    "10 orang yang ada di belakang akan menentukan kamera Kodak mana yang paling vintage"
                ],
            }]
            candidate["overlay_events"] = [{
                "stage": "hook",
                "start_seconds": 10.0,
                "end_seconds": 12.5,
                "on_screen_text": "Kamera Kodak Paling Vintage?",
                "text_placement": "top",
            }]
            captured = {}

            def fake_render(*args):
                captured["subtitle_path"] = args[5]
                captured["overlay_text_path"] = args[6]
                captured["overlay_events"] = args[8]
                return True, ""

            with patch.object(R, "render_clip", side_effect=fake_render):
                results = R.render_all(
                    Path("source.mp4"), [candidate], Path(td),
                    subtitle_segments=[{"start": 10.0, "end": 12.0, "text": "kamera Kodak"}],
                )

            self.assertTrue(results[0]["ok"])
            self.assertTrue(results[0]["overlays_suppressed"])
            self.assertEqual(results[0]["overlay_suppression_reason"], "source_caption_text_detected")
            self.assertIsNone(captured["overlay_text_path"])
            self.assertEqual(captured["overlay_events"], [])
            self.assertIsNone(captured["subtitle_path"])
            self.assertTrue(results[0]["subtitles_suppressed"])

    def test_missing_visual_context_suppresses_ai_overlay_placement(self):
        with tempfile.TemporaryDirectory() as td:
            candidate = mk_cand("HOOK", 10.0, 20.0)
            candidate["overlay_events"] = [{
                "stage": "hook",
                "start_seconds": 10.0,
                "end_seconds": 12.5,
                "on_screen_text": "Kamera Kodak Paling Vintage?",
                "text_placement": "top",
            }]
            captured = {}

            def fake_render(*args):
                captured["overlay_events"] = args[8]
                return True, ""

            with patch.object(R, "render_clip", side_effect=fake_render):
                results = R.render_all(Path("source.mp4"), [candidate], Path(td))

            self.assertTrue(results[0]["overlays_suppressed"])
            self.assertEqual(results[0]["overlay_suppression_reason"], "visual_context_unavailable")
            self.assertEqual(captured["overlay_events"], [])

    def test_missing_visual_context_suppresses_ai_overlay_but_keeps_transcript_subtitles(self):
        with tempfile.TemporaryDirectory() as td:
            candidate = mk_cand("HOOK", 10.0, 20.0)
            candidate["overlay_events"] = [{
                "stage": "hook",
                "start_seconds": 10.0,
                "end_seconds": 12.5,
                "on_screen_text": "Kamera Kodak Paling Vintage?",
                "text_placement": "top",
            }]
            captured = {}

            def fake_render(*args):
                captured["subtitle_path"] = args[5]
                captured["overlay_events"] = args[8]
                return True, ""

            with patch.object(R, "render_clip", side_effect=fake_render):
                results = R.render_all(
                    Path("source.mp4"), [candidate], Path(td),
                    subtitle_segments=[{"start": 10.0, "end": 12.0, "text": "kamera Kodak"}],
                )

            self.assertTrue(results[0]["overlays_suppressed"])
            self.assertFalse(results[0]["subtitles_suppressed"])
            self.assertEqual(results[0]["overlay_suppression_reason"], "visual_context_unavailable")
            self.assertEqual(captured["overlay_events"], [])
            self.assertIsNotNone(captured["subtitle_path"])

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


class TestFFmpegSubtitleIntegration(unittest.TestCase):
    """Exercise the real FFmpeg/libass path with a tiny generated fixture."""

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "FFmpeg and ffprobe are not installed",
    )
    def test_real_subtitle_render_produces_valid_audio_video_mp4(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "synthetic-source.mp4"
            subtitle = root / "synthetic-caption.srt"
            output = root / "rendered-with-subtitle.mp4"

            filters = subprocess.run(
                ["ffmpeg", "-hide_banner", "-filters"],
                capture_output=True, text=True, timeout=30, check=True,
            ).stdout
            if " subtitles " not in filters:
                self.skipTest("Installed FFmpeg build does not expose the subtitles/libass filter")

            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=2",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
                "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(source),
            ], capture_output=True, text=True, timeout=60, check=True)

            subtitle.write_text(
                "1\n00:00:00,200 --> 00:00:01,700\nAUTOCLIP SUBTITLE SMOKE TEST\n",
                encoding="utf-8",
            )
            overlay = root / "synthetic-overlay.txt"
            overlay.write_text("AI PRODUCER OVERLAY SMOKE TEST", encoding="utf-8")
            ok, error = R.render_clip(
                source, 0, 2, output, subtitle_path=subtitle,
                overlay_text_path=overlay, text_placement="upper_third",
            )
            self.assertTrue(ok, error)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)

            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type,width,height", "-of", "json", str(output),
            ], capture_output=True, text=True, timeout=30, check=True)
            streams = __import__("json").loads(probe.stdout)["streams"]
            video = [stream for stream in streams if stream.get("codec_type") == "video"]
            audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
            self.assertTrue(video, "Rendered MP4 is missing its video stream")
            self.assertTrue(audio, "Rendered MP4 is missing its audio stream")
            self.assertEqual((video[0]["width"], video[0]["height"]), (720, 1280))

            timed_output = root / "rendered-with-timed-stage.mp4"
            ok, error = R.render_clip(
                source, 0, 2, timed_output, subtitle_path=subtitle,
                overlay_events=[{
                    "stage": "reveal",
                    "text_path": str(overlay),
                    "text_placement": "upper_third",
                    "start_seconds": 0.25,
                    "end_seconds": 1.25,
                }],
                subtitle_style="bold",
            )
            self.assertTrue(ok, error)
            self.assertTrue(timed_output.is_file())
            timed_probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                "-of", "json", str(timed_output),
            ], capture_output=True, text=True, timeout=30, check=True)
            self.assertTrue(any(
                stream.get("codec_type") == "video"
                for stream in __import__("json").loads(timed_probe.stdout)["streams"]
            ))
