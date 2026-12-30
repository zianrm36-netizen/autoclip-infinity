#!/usr/bin/env python3
"""Tests for full_pipeline orchestrator (M5.4)."""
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
00:00:00,000 --> 00:00:02,000
Kali ini kita bandingkan hasil restorasi ini.

2
00:00:02,500 --> 00:00:05,000
Tapi kondisinya masih rusak.

3
00:00:06,000 --> 00:00:09,000
Apa yang sebenarnya terjadi?

4
00:00:09,000 --> 00:00:13,000
Kita belum tahu bagaimana hasil akhirnya.

5
00:00:14,000 --> 00:00:16,000
Inilah hasil pengecatan motor.

6
00:00:29,000 --> 00:00:31,000
Hasil akhirnya keren banget.
"""

EMPTY_MATCH_SRT = """1
00:00:00,000 --> 00:00:03,000
random text without any keyword match

2
00:00:04,000 --> 00:00:07,000
just another plain sentence here
"""


def make_srt(td: Path, content: str = SAMPLE_SRT, name: str = "t.srt") -> Path:
    p = td / name
    p.write_text(content)
    return p


def make_video(td: Path, name: str = "v.mp4") -> Path:
    p = td / name
    p.write_bytes(b"fake video bytes")
    return p


class TestValidateInputs(unittest.TestCase):
    def test_both_exist(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ok, err = FP.validate_inputs(make_video(td_p), make_srt(td_p))
            self.assertTrue(ok)
            self.assertEqual(err, "")

    def test_video_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ok, err = FP.validate_inputs(td_p / "missing.mp4", make_srt(td_p))
            self.assertFalse(ok)
            self.assertIn("video not found", err)

    def test_video_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video_dir = td_p / "video.mp4"
            video_dir.mkdir()
            ok, err = FP.validate_inputs(video_dir, make_srt(td_p))
            self.assertFalse(ok)
            self.assertIn("video not found", err)

    def test_empty_video_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            empty_video = td_p / "empty.mp4"
            empty_video.touch()
            ok, err = FP.validate_inputs(empty_video, make_srt(td_p))
            self.assertFalse(ok)
            self.assertIn("video file is empty", err)

    def test_srt_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ok, err = FP.validate_inputs(make_video(td_p), td_p / "missing.srt")
            self.assertFalse(ok)
            self.assertIn("transcript SRT not found", err)


class TestBuildStoryReport(unittest.TestCase):
    def test_report_structure(self):
        segs = [{"index": 1, "start": 0.0, "end": 2.0, "duration": 2.0, "text": "a"}]
        cands = [{"category": "HOOK", "rule_score": 35}]
        seqs = [{"stages": {}, "completed_stages": [], "sequence_complete": False}]
        report = FP.build_story_report(segs, cands, seqs, "test.srt")
        self.assertEqual(report["analyzer_version"], "AI_EDITORIAL_1.10")
        self.assertEqual(report["editorial_policy"]["status"], "ai_decided_with_deterministic_safety_validation")
        self.assertEqual(report["editorial_policy"]["accepted"], 1)
        self.assertEqual(report["source"], "test.srt")
        self.assertEqual(report["segment_count"], 1)
        self.assertEqual(report["candidate_count"], 1)
        self.assertEqual(report["sequence_count"], 1)
        self.assertIn("category_summary", report)
        self.assertEqual(report["category_summary"]["HOOK"], 1)
        self.assertEqual(report["category_summary"]["PAYOFF"], 0)


class TestPipelineOptionValidation(unittest.TestCase):
    def test_invalid_max_clips_rejected_before_output_creation(self):
        for value in (0, -1, True, 1.5, "3"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "must-not-exist"
                with self.assertRaisesRegex(ValueError, "max_clips"):
                    FP.run_pipeline("video.mp4", "transcript.srt", out, max_clips=value)
                self.assertFalse(out.exists())

    def test_invalid_min_confidence_rejected_even_without_router(self):
        for value in (-1, 11, 7.5, True, "7"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "must-not-exist"
                with self.assertRaisesRegex(ValueError, "min_confidence"):
                    FP.run_pipeline("video.mp4", "transcript.srt", out, min_confidence=value)
                self.assertFalse(out.exists())

    def test_valid_options_allow_no_router_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with patch.object(FP, "render_all", return_value=_fake_render([True])):
                report = FP.run_pipeline(
                    make_video(root), make_srt(root), root / "out",
                    max_clips=3, min_confidence=8,
                )
            self.assertEqual(report["status"], "completed_ai_unavailable")
            self.assertEqual(report["min_confidence"], 8)


class TestProducerBlueprintValidation(unittest.TestCase):
    def valid_blueprint(self):
        return {
            "schema_version": 1,
            "campaign_type": "restoration_transformation",
            "target_audience": "Penonton otomotif",
            "objective": "Menampilkan perubahan motor",
            "creative_concept": "Before and after yang faktual",
            "clips": [{
                "clip_id": "CLIP_01",
                "category": "HOOK",
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "hook": "Lihat perubahan motor ini",
                "story_beat": "Tunjukkan kondisi awal lalu hasil",
                "on_screen_text": "MOTOR INI BERUBAH",
                "text_placement": "upper_third",
                "visual_direction": "Sorot perubahan bodi",
                "subtitle_style": "bold",
                "cta": "",
                "evidence": "Kali ini kita bandingkan hasil restorasi ini",
            }],
        }

    def test_blueprint_is_accepted_when_evidence_is_grounded_in_transcript(self):
        segments = [{"text": "Kali ini kita bandingkan hasil restorasi ini."}]
        result = FP.validate_producer_blueprint(self.valid_blueprint(), segments, 31.0)
        self.assertEqual(result["clips"][0]["category"], "HOOK")

    def test_creative_blueprint_without_source_quote_is_allowed_without_fabricating_evidence(self):
        blueprint = self.valid_blueprint()
        blueprint["clips"][0]["evidence"] = ""
        result = FP.validate_producer_blueprint(
            blueprint, [{"text": "Sumber video belum disertakan dalam percakapan AI Producer."}], 31.0
        )
        self.assertEqual(result["clips"][0]["evidence"], "")

    def test_blueprint_rejects_evidence_not_present_in_selected_source(self):
        blueprint = self.valid_blueprint()
        blueprint["clips"][0]["evidence"] = "Motor ini punya tenaga 200 HP"
        with self.assertRaisesRegex(ValueError, "not grounded"):
            FP.validate_producer_blueprint(
                blueprint, [{"text": "Kali ini kita bandingkan hasil restorasi ini."}], 31.0
            )

    def test_blueprint_prompt_context_is_bounded_and_does_not_expose_model_timestamps(self):
        blueprint = self.valid_blueprint()
        blueprint["clips"][0]["start_seconds"] = 1.0
        blueprint["clips"][0]["end_seconds"] = 2.0
        blueprint["clips"][0]["visual_direction"] = "V" * 400
        blueprint["campaign_rules"] = {
            "must_include": ["Honda ADV 150"],
            "must_avoid": ["klaim termurah"],
            "required_cta": "Cek link di bio",
            "required_hashtags": ["#honda"],
            "platform": "tiktok",
            "max_clip_duration_seconds": 45,
        }
        context = FP.producer_blueprint_prompt_context(blueprint)
        self.assertNotIn("start_seconds", json.dumps(context))
        self.assertNotIn("end_seconds", json.dumps(context))
        self.assertLessEqual(len(context["clips"][0]["visual_direction"]), 180)
        self.assertEqual(context["campaign_rules"]["must_include"], ["Honda ADV 150"])
        self.assertEqual(context["campaign_rules"]["max_clip_duration_seconds"], 45)

    def test_blueprint_rejects_timestamp_beyond_source_duration(self):
        blueprint = self.valid_blueprint()
        blueprint["clips"][0]["end_seconds"] = 90.0
        with self.assertRaisesRegex(ValueError, "exceeds source duration"):
            FP.validate_producer_blueprint(
                blueprint, [{"text": "Kali ini kita bandingkan hasil restorasi ini."}], 31.0
            )

    def test_run_pipeline_fails_closed_before_ai_or_render_when_blueprint_mismatches_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            blueprint = self.valid_blueprint()
            blueprint["clips"][0]["evidence"] = "Kutipan yang tidak ada di sumber"
            with patch.object(FP, "detect_shot_boundaries") as detect, patch.object(FP, "render_all") as render:
                report = FP.run_pipeline(
                    make_video(root), make_srt(root), root / "out",
                    producer_blueprint=blueprint,
                )
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["producer_blueprint_status"], "rejected")
            self.assertTrue(any("producer_blueprint_validation" in item for item in report["errors"]))
            detect.assert_not_called()
            render.assert_not_called()


class TestLegacyHarpCheckpointRetirement(unittest.TestCase):
    def test_same_checkpoint_directory_reuses_without_overwrite_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video = make_video(root)
            srt = make_srt(root)
            checkpoint_dir = root / "checkpoints"
            identity = {
                "task_id": "task-1",
                "source_sha256": "a" * 64,
            }
            with patch.object(FP, "render_all", return_value=_fake_render([True])):
                first = FP.run_pipeline(
                    video, srt, root / "out-first",
                    job_id="CHECKPOINT-REUSE-001",
                    checkpoint_dir=checkpoint_dir,
                    checkpoint_identity=identity,
                )
                second = FP.run_pipeline(
                    video, srt, root / "out-second",
                    job_id="CHECKPOINT-REUSE-001",
                    checkpoint_dir=checkpoint_dir,
                    checkpoint_identity=identity,
                )
            self.assertEqual(first["status"], "completed_ai_unavailable")
            self.assertEqual(second["status"], "completed_ai_unavailable")
            self.assertTrue(second["stage_cache_enabled"])
            self.assertIn("visual_analysis", second["stage_cache"]["restored"])
            self.assertFalse((checkpoint_dir / "harp_analysis.json").exists())


class TestRunPipelineEarlyFailures(unittest.TestCase):
    def test_video_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            report = FP.run_pipeline(
                td_p / "missing.mp4",
                make_srt(td_p),
                td_p / "out",
            )
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("video not found" in e for e in report["errors"]))
            self.assertTrue((td_p / "out" / "pipeline_report.json").exists())

    def test_srt_missing(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            report = FP.run_pipeline(
                make_video(td_p),
                td_p / "missing.srt",
                td_p / "out",
            )
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("transcript SRT not found" in e for e in report["errors"]))

    def test_malformed_srt(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_srt = td_p / "bad.srt"
            bad_srt.write_text("1\n00:00:00,000 --> 00:00:05,000\nvalid\n\n2\n00:00:10,000 --> 00:00:05,000\nend before start\n")
            report = FP.run_pipeline(make_video(td_p), bad_srt, td_p / "out")
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("srt_parse_error" in e for e in report["errors"]))

    def test_empty_segments(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            empty_srt = td_p / "empty.srt"
            empty_srt.write_text("")
            report = FP.run_pipeline(make_video(td_p), empty_srt, td_p / "out")
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("no valid srt segments" in e for e in report["errors"]))


def _fake_verify_result(before=3, after=2, ai_verified=True, fallback=None, provider="groq"):
    verified = [
        {
            "tipe": "ai_editorial", "category": "HOOK",
            "start_seconds": 0.0, "end_seconds": 30.0,
            "duration_seconds": 30.0, "rule_score": 80, "editorial_score": 8.0,
            "evidence": f"v{i}", "ai_verified": True,
            "ai_confidence": 9, "ai_reason": "ok",
            "segmen": {
                "hook": {"start": 0.0, "end": 2.5, "teks": "Hook", "skor": 8, "sentence_boundary": True},
                "attention": {"start": 2.5, "end": 14.0, "teks": "Attention", "skor": 8, "sentence_boundary": True},
                "reveal": {"start": 14.0, "end": 22.0, "teks": "Reveal", "skor": 8, "sentence_boundary": True},
                "payoff": {"start": 22.0, "end": 29.5, "teks": "Payoff", "skor": 9, "sentence_boundary": True},
            },
        }
        for i in range(after)
    ]
    rejected = [
        {"candidate": {"category": "X"}, "ai_confidence": 3, "ai_reason": "low"}
        for _ in range(before - after)
    ]
    return {
        "ai_verified": ai_verified,
        "ai_provider_used": provider if ai_verified else None,
        "ai_confidence_threshold": 7,
        "candidates_before": before,
        "candidates_after": after,
        "verified_candidates": verified,
        "rejected_candidates": rejected,
        "fallback_reason": fallback,
    }


def _fake_quality_control(render_results, status="passed"):
    clips = [
        {"index": index, "filename": clip.get("filename"), "status": status}
        for index, clip in enumerate(render_results)
    ]
    return {
        "status": status,
        "reason": None if status == "passed" else "synthetic_review",
        "clips_reviewed": len(clips),
        "clips_passed": len(clips) if status == "passed" else 0,
        "clips_review": len(clips) if status == "review" else 0,
        "clips_rejected": len(clips) if status == "rejected" else 0,
        "clips": clips,
        "execution_authorized": False,
        "drive_write_authorized": False,
    }


def _fake_render(results_ok: list[bool]):
    out = []
    for i, ok in enumerate(results_ok, 1):
        out.append({
            "index": i, "category": "HOOK",
            "start_seconds": float(i), "end_seconds": float(i + 2),
            "duration_seconds": 2.0, "filename": f"HOOK_{i:02d}_{i}s.mp4",
            "output_path": f"/tmp/x{i}.mp4", "rule_score": 35,
            "evidence": f"e{i}", "ok": ok,
            "error": "" if ok else "boom",
        })
    return out


def _fake_discovery_result(candidates=None):
    if candidates is None:
        candidates = [{
            "tipe": "ai_editorial", "category": "HOOK",
            "start_seconds": 0.0, "end_seconds": 30.0,
            "duration_seconds": 30.0, "rule_score": 80.0,
            "editorial_score": 8.0, "evidence": "synthetic editorial evidence",
            "segmen": {
                "hook": {"start": 0.0, "end": 2.5, "teks": "Hook", "skor": 8, "sentence_boundary": True},
                "attention": {"start": 2.5, "end": 14.0, "teks": "Attention", "skor": 8, "sentence_boundary": True},
                "reveal": {"start": 14.0, "end": 22.0, "teks": "Reveal", "skor": 8, "sentence_boundary": True},
                "payoff": {"start": 22.0, "end": 29.5, "teks": "Payoff", "skor": 9, "sentence_boundary": True},
            },
        }]
    return {
        "status": "success", "ai_verified": True,
        "candidates": candidates, "rejected_candidates": [],
        "candidates_before": len(candidates), "candidates_after": len(candidates),
        "ai_provider_used": "groq", "fallback_reason": None,
        "execution_authorized": False, "drive_write_authorized": False,
    }


class TestRunPipelineFlow(unittest.TestCase):
    def test_happy_path_with_router(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=_fake_verify_result()), \
                 patch.object(FP, "render_all", return_value=_fake_render([True, True])) as render_mock, \
                 patch.object(FP, "assess_rendered_clips", side_effect=lambda clips, *args, **kwargs: _fake_quality_control(clips)):
                report = FP.run_pipeline(video, srt, out, router=object(), job_id="TEST-001")
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["counts"]["clips_rendered"], 2)
            self.assertEqual(report["counts"]["clips_failed"], 0)
            self.assertTrue(report["ai_verified"])
            self.assertEqual(report["ai_provider_used"], "groq")
            self.assertEqual(render_mock.call_args.kwargs["subtitle_segments"], FP.parse_srt(srt))
            self.assertTrue((out / "story_candidates.json").exists())
            self.assertTrue((out / "verified_candidates.json").exists())
            self.assertTrue((out / "pipeline_report.json").exists())

    def test_visual_evidence_and_editing_directions_flow_to_renderer(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video = make_video(root)
            srt = make_srt(root)
            out = root / "out"
            visual_result = {
                "status": "success", "provider": "gemini", "frames_analyzed": 1,
                "scenes": [{
                    "timestamp_seconds": 5.0,
                    "description": "close-up bodi motor",
                    "action": "kamera menyorot panel",
                    "objects": ["motor"],
                    "text_regions": ["upper third"],
                }],
            }
            verified = _fake_verify_result(before=1, after=1)
            directed_candidates = [
                dict(verified["verified_candidates"][0],
                     on_screen_text="RESTORASI TOTAL",
                     text_placement="upper_third",
                     subtitle_style="bold",
                     overlay_events=[{
                         "stage": "hook",
                         "start_seconds": verified["verified_candidates"][0]["start_seconds"],
                         "end_seconds": verified["verified_candidates"][0]["start_seconds"] + 2.5,
                         "on_screen_text": "RESTORASI TOTAL",
                         "text_placement": "upper_third",
                         "visual_direction": "Sorot bodi motor",
                     }])
            ]
            director_result = {
                "status": "success", "directions": [{"index": 0}],
                "candidates": directed_candidates,
                "execution_authorized": False, "drive_write_authorized": False,
            }
            campaign_result = {
                "status": "success",
                "strategy": {
                    "campaign_type": "restoration_transformation",
                    "confidence": 9,
                    "primary_angle": "transformasi sebelum dan sesudah",
                },
                "execution_authorized": False, "drive_write_authorized": False,
            }
            with patch.object(FP, "analyze_video", return_value=visual_result) as vision, \
                 patch.object(FP, "analyze_campaign", return_value=campaign_result) as campaign, \
                 patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=verified) as verify, \
                 patch.object(FP, "direct_candidates", return_value=director_result) as director, \
                 patch.object(FP, "render_all", return_value=_fake_render([True])) as render, \
                 patch.object(FP, "assess_rendered_clips", side_effect=lambda clips, *args, **kwargs: _fake_quality_control(clips)):
                report = FP.run_pipeline(
                    video, srt, out, router=object(), enable_visual_analysis=True
                )
            self.assertEqual(report["visual_analysis_status"], "success")
            self.assertEqual(report["visual_frames_analyzed"], 1)
            self.assertEqual(report["editing_directions_status"], "success")
            self.assertEqual(report["campaign_strategy_status"], "success")
            self.assertEqual(report["campaign_type"], "restoration_transformation")
            self.assertTrue((out / "campaign_strategy.json").exists())
            self.assertTrue((out / "visual_analysis.json").exists())
            self.assertTrue((out / "editing_directions.json").exists())
            verify_candidates = verify.call_args.args[0]
            self.assertEqual(
                verify_candidates[0]["visual_context"][0]["description"],
                "close-up bodi motor",
            )
            self.assertEqual(render.call_args.args[1][0]["on_screen_text"], "RESTORASI TOTAL")
            self.assertEqual(render.call_args.args[1][0]["text_placement"], "upper_third")
            self.assertEqual(render.call_args.args[1][0]["subtitle_style"], "bold")
            self.assertEqual(render.call_args.args[1][0]["overlay_events"][0]["stage"], "hook")
            vision.assert_called_once()
            director.assert_called_once()
            campaign.assert_called_once()
            self.assertEqual(
                director.call_args.args[2]["campaign_type"],
                "restoration_transformation",
            )
    def test_no_router_provided(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "render_all", return_value=_fake_render([True])) as render_mock:
                report = FP.run_pipeline(video, srt, out, router=None)
            self.assertFalse(report["ai_verified"])
            self.assertEqual(report["ai_editorial_fallback_reason"], "no_router_provided")
            self.assertEqual(report["status"], "completed_ai_unavailable")
            self.assertEqual(report["counts"].get("verified", 0), 0)
            render_mock.assert_not_called()

    def test_verify_exception_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", side_effect=RuntimeError("boom")) as verify_mock:
                with patch.object(FP, "render_all", return_value=_fake_render([True])) as render_mock:
                    report = FP.run_pipeline(video, srt, out, router=object())
            self.assertFalse(report["ai_verified"])
            self.assertIn("verify_exception", report["fallback_reason"])
            self.assertEqual(report["status"], "completed_ai_unavailable")
            self.assertEqual(report["counts"]["verified"], 0)
            verify_mock.assert_called_once()
            render_mock.assert_not_called()
    def test_verify_returns_zero_verified(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            zero = _fake_verify_result(before=3, after=0, ai_verified=True)
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=zero):
                report = FP.run_pipeline(video, srt, out, router=object())
            self.assertEqual(report["status"], "completed_no_verified_candidates")
            self.assertEqual(report["counts"]["verified"], 0)

    def test_no_router_does_not_use_heuristic_candidate_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p, content=EMPTY_MATCH_SRT)
            out = td_p / "out"
            report = FP.run_pipeline(video, srt, out)
            self.assertEqual(report["status"], "completed_ai_unavailable")
            self.assertEqual(report["counts"]["candidates"], 0)
            self.assertTrue((out / "story_candidates.json").exists())


    def test_visual_and_campaign_run_before_ai_discovery_even_when_no_candidate_exists(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video, srt, out = make_video(root), make_srt(root), root / "out"
            order = []
            visual = {
                "status": "success", "provider": "gemini", "frames_analyzed": 2,
                "scenes": [{"timestamp_seconds": 10.0, "description": "camera close-up"}],
            }
            campaign = {
                "status": "success",
                "strategy": {"campaign_type": "product_review", "confidence": 8},
                "execution_authorized": False, "drive_write_authorized": False,
            }
            empty = {
                "status": "success", "ai_verified": True, "candidates": [],
                "rejected_candidates": [], "candidates_before": 0, "candidates_after": 0,
                "ai_provider_used": "groq", "fallback_reason": None,
            }
            def run_visual(*args, **kwargs):
                order.append("visual")
                return visual
            def run_campaign(*args, **kwargs):
                order.append("campaign")
                return campaign
            def run_discovery(*args, **kwargs):
                order.append("discovery")
                return empty
            with patch.object(FP, "analyze_video", side_effect=run_visual), \
                 patch.object(FP, "analyze_campaign", side_effect=run_campaign), \
                 patch.object(FP, "discover_candidates", side_effect=run_discovery), \
                 patch.object(FP, "verify_candidates") as verify, \
                 patch.object(FP, "render_all") as render:
                report = FP.run_pipeline(
                    video, srt, out, router=object(), enable_visual_analysis=True
                )
            self.assertEqual(order, ["visual", "campaign", "discovery"])
            self.assertEqual(report["status"], "completed_no_candidates")
            self.assertEqual(report["visual_analysis_status"], "success")
            self.assertEqual(report["campaign_strategy_status"], "success")
            self.assertTrue((out / "visual_analysis.json").is_file())
            self.assertTrue((out / "campaign_strategy.json").is_file())
            verify.assert_not_called()
            render.assert_not_called()

    def test_quality_review_is_reported_without_blocking_rendered_production(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video, srt, out = make_video(root), make_srt(root), root / "out"
            verified = _fake_verify_result(before=1, after=1)
            render_results = _fake_render([True])
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=verified), \
                 patch.object(FP, "analyze_campaign", return_value={
                     "status": "unavailable", "strategy": None,
                 }), \
                 patch.object(FP, "direct_candidates", return_value={
                     "status": "unavailable", "directions": [],
                     "candidates": verified["verified_candidates"],
                 }), \
                 patch.object(FP, "render_all", return_value=render_results), \
                 patch.object(FP, "assess_rendered_clips", return_value=_fake_quality_control(render_results, "review")):
                report = FP.run_pipeline(video, srt, out, router=object())
            self.assertEqual(report["status"], "completed_with_qc_warnings")
            self.assertEqual(report["production_status"], "rendered")
            self.assertEqual(report["quality_control"]["clips_review"], 1)
            self.assertEqual(report["quality_control_status"], "review")
            self.assertTrue((out / "quality_control.json").is_file())
            self.assertEqual(report["counts"]["quality_review"], 1)

    def test_render_partial_failure(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=_fake_verify_result()), \
                 patch.object(FP, "render_all", return_value=_fake_render([True, False])):
                report = FP.run_pipeline(video, srt, out, router=object())
            self.assertEqual(report["status"], "completed_partial")
            self.assertEqual(report["counts"]["clips_rendered"], 1)
            self.assertEqual(report["counts"]["clips_failed"], 1)

    def test_render_all_fail(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=_fake_verify_result()), \
                 patch.object(FP, "render_all", return_value=_fake_render([False, False])):
                report = FP.run_pipeline(video, srt, out, router=object())
            self.assertEqual(report["status"], "failed_render")
            self.assertTrue(any("clips failed to render" in e for e in report["errors"]))

    def test_render_exception(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=_fake_verify_result()), \
                 patch.object(FP, "render_all", side_effect=RuntimeError("ffmpeg exploded")):
                report = FP.run_pipeline(video, srt, out, router=object())
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("render_error" in e for e in report["errors"]))

    def test_report_file_written_with_duration(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            video = make_video(td_p)
            srt = make_srt(td_p)
            out = td_p / "out"
            with patch.object(FP, "discover_candidates", return_value=_fake_discovery_result()), \
                 patch.object(FP, "verify_candidates", return_value=_fake_verify_result()), \
                 patch.object(FP, "render_all", return_value=_fake_render([True])), \
                 patch.object(FP, "assess_rendered_clips", side_effect=lambda clips, *args, **kwargs: _fake_quality_control(clips)):
                FP.run_pipeline(video, srt, out, router=object(), job_id="MY-JOB")
            report_file = out / "pipeline_report.json"
            self.assertTrue(report_file.exists())
            data = json.loads(report_file.read_text())
            self.assertEqual(data["job_id"], "MY-JOB")
            self.assertIn("duration_seconds", data)
            self.assertIn("finished_at", data)
            self.assertEqual(data["files"]["pipeline_report"], str(report_file))
