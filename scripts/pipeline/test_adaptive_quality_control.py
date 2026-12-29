"""Tests for adaptive post-render quality control."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.pipeline.adaptive_quality_control import (
    VISION_FRAMES_PER_CLIP, _build_review_prompt, _parse_ai_review, assess_rendered_clips, inspect_rendered_clip,
)


def ffprobe_payload(duration=30.0, width=720, height=1280, codec="h264", audio=True):
    streams = [{
        "codec_type": "video", "codec_name": codec,
        "width": width, "height": height, "avg_frame_rate": "30/1",
    }]
    if audio:
        streams.append({"codec_type": "audio", "codec_name": "aac"})
    return json.dumps({"format": {"duration": str(duration)}, "streams": streams})


def fake_runner_factory(probe=None, decode_returncode=0):
    def run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return SimpleNamespace(returncode=0, stdout=probe or ffprobe_payload(), stderr="")
        return SimpleNamespace(returncode=decode_returncode, stdout="", stderr="decode failed")
    return run


def clip_fixture(path):
    path.write_bytes(b"fake mp4 bytes")
    return {
        "ok": True, "index": 1, "filename": "HOOK_01_0s.mp4",
        "output_path": str(path), "category": "HOOK",
        "start_seconds": 10.0, "end_seconds": 40.0,
        "duration_seconds": 30.0, "rule_score": 55,
        "evidence": "Lihat hasil restorasi motor ini",
    }


def candidate_fixture():
    return {
        "tipe": "harp", "start_seconds": 10.0, "end_seconds": 40.0,
        "skor_harp": 8.5,
        "segmen": {
            "hook": {"start": 10.0, "end": 12.0, "teks": "Lihat hasil restorasi", "skor": 8},
            "attention": {"start": 12.0, "end": 24.0, "teks": "Kondisi awal rusak", "skor": 8},
            "reveal": {"start": 24.0, "end": 30.0, "teks": "Proses pengecatan", "skor": 8},
            "payoff": {"start": 30.0, "end": 40.0, "teks": "Hasil akhirnya mengkilap", "skor": 9},
        },
        "overlay_events": [{
            "stage": "hook", "on_screen_text": "HASIL RESTORASI",
            "text_placement": "upper_third",
        }],
    }


def ai_response(decision="pass", score=9, visual_requirement_checks=None):
    row = {
        "index": 0, "score": score, "decision": decision,
        "campaign_alignment": True, "story_coherence": True,
        "text_evidence_alignment": True, "visual_alignment": True,
        "issues": [], "recommendations": [],
    }
    if visual_requirement_checks is not None:
        row["visual_requirement_checks"] = visual_requirement_checks
    return json.dumps({"results": [row]})


class FakeRouter:
    def __init__(self, content=None, ok=True):
        self.content = content or ai_response()
        self.ok = ok
        self.calls = []

    def route_call(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(ok=self.ok, content=self.content)



class SequenceRouter:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = []

    def route_call(self, messages):
        self.calls.append(messages)
        index = min(len(self.calls) - 1, len(self.contents) - 1)
        return SimpleNamespace(ok=True, content=self.contents[index])


class AdaptiveQualityControlTests(unittest.TestCase):
    def test_all_clips_are_reviewed_in_bounded_batches_above_five(self):
        with tempfile.TemporaryDirectory() as td:
            clips = [
                clip_fixture(Path(td) / f"clip-{index}.mp4")
                for index in range(6)
            ]
            router = SequenceRouter([
                json.dumps({"results": [
                    {"index": index, "score": 9, "decision": "pass",
                     "campaign_alignment": True, "story_coherence": True,
                     "text_evidence_alignment": True, "visual_alignment": True,
                     "issues": [], "recommendations": []}
                    for index in range(5)
                ]}),
                json.dumps({"results": [
                    {"index": 0, "score": 9, "decision": "pass",
                     "campaign_alignment": True, "story_coherence": True,
                     "text_evidence_alignment": True, "visual_alignment": True,
                     "issues": [], "recommendations": []}
                ]}),
            ])
            result = assess_rendered_clips(
                clips, [candidate_fixture()], {}, router,
                enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini",
                    "frames_analyzed": max_frames, "scenes": [{"description": "visual"}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["clips_reviewed"], 6)
        self.assertEqual(result["clips_passed"], 6)
        self.assertEqual([item["index"] for item in result["clips"]], list(range(6)))
        self.assertEqual(len(router.calls), 7)  # one repair retry, then one request per clip
        self.assertEqual(result["diagnostics"]["batch_count"], 2)
        for call in router.calls:
            prompt = call[0]["content"]
            self.assertEqual(prompt.count('"filename"'), 1)
        self.assertEqual(router.calls[1][0]["content"].count("HOOK_01_0s.mp4"), 1)
        self.assertIn('"index":0', router.calls[1][0]["content"])

    def test_product_review_qc_distinguishes_spoken_specs_from_live_stress_tests(self):
        prompt = _build_review_prompt(
            [{
                "index": 0,
                "clip": {"category": "HOOK", "evidence": "Waterproof dan shockproof; hasil foto alam juara"},
                "visual_evidence": [{"description": "Kamera dipegang presenter dan foto gunung ditampilkan"}],
            }],
            {"campaign_type": "product_review"},
        )
        self.assertIn("independent, first-principles post-render quality reviewer", prompt)
        self.assertIn("Evaluate THIS run and THIS rendered clip from scratch", prompt)
        self.assertIn("Treat candidate labels, editorial scores, AI explanations", prompt)
        self.assertIn("distinguish spoken specifications from demonstrations", prompt)
        self.assertIn("do not require a live waterproof/shockproof stress test", prompt)
        self.assertIn("A visible product plus a sample photo can support", prompt)
        self.assertIn("visual_requirement_checks", prompt)
        self.assertIn("verbatim quote from that clip's supplied visual_evidence", prompt)
        self.assertEqual(VISION_FRAMES_PER_CLIP, 4)

    def test_technical_inspection_passes_h264_portrait_full_decode(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            result = inspect_rendered_clip(clip, runner=fake_runner_factory())
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["checks"]["full_decode"])
        self.assertTrue(result["checks"]["portrait_720x1280"])

    def test_rejects_resolution_codec_duration_and_decode_failures(self):
        cases = [
            (ffprobe_payload(width=1080, height=1920), 0, "resolution_not_720x1280"),
            (ffprobe_payload(codec="hevc"), 0, "video_codec_not_h264"),
            (ffprobe_payload(duration=20), 0, "duration_mismatch"),
            (ffprobe_payload(), 1, "full_decode_failed"),
        ]
        for payload, decode_code, expected_reason in cases:
            with self.subTest(reason=expected_reason), tempfile.TemporaryDirectory() as td:
                clip = clip_fixture(Path(td) / "clip.mp4")
                result = inspect_rendered_clip(
                    clip, runner=fake_runner_factory(payload, decode_code)
                )
                self.assertIn(expected_reason, result["reasons"])
                self.assertEqual(result["status"], "rejected")

    def test_rejects_invalid_frame_rate(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            payload = ffprobe_payload().replace('"avg_frame_rate": "30/1"', '"avg_frame_rate": "0/0"')
            result = inspect_rendered_clip(clip, runner=fake_runner_factory(payload))
        self.assertEqual(result["status"], "rejected")
        self.assertIn("frame_rate_out_of_range", result["reasons"])

    def test_missing_audio_requires_human_review_not_automatic_pass(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            result = inspect_rendered_clip(
                clip, runner=fake_runner_factory(ffprobe_payload(audio=False))
            )
        self.assertEqual(result["status"], "review")
        self.assertIn("audio_stream_missing", result["reasons"])

    def test_missing_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            clip = {
                "output_path": str(Path(td) / "missing.mp4"),
                "duration_seconds": 30,
            }
            result = inspect_rendered_clip(clip)
        self.assertEqual(result["status"], "rejected")
        self.assertIn("rendered_file_missing", result["reasons"])

    def test_ai_review_parser_requires_complete_boolean_checks(self):
        parsed = _parse_ai_review(ai_response(), 1)
        self.assertEqual(parsed[0]["score"], 9)
        bad = json.loads(ai_response())
        del bad["results"][0]["visual_alignment"]
        with self.assertRaisesRegex(ValueError, "visual_alignment"):
            _parse_ai_review(json.dumps(bad), 1)
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            _parse_ai_review('{"results":[]}', 1)

    def test_full_assessment_passes_only_with_technical_visual_and_ai_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            router = FakeRouter()
            result = assess_rendered_clips(
                [clip], [candidate_fixture()],
                {"strategy": {"campaign_type": "restoration_transformation"}},
                router, enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini",
                    "frames_analyzed": max_frames,
                    "scenes": [
                        {"timestamp_seconds": 7.5, "description": "motor sebelum dicat"},
                        {"timestamp_seconds": 22.5, "description": "hasil motor setelah dicat"},
                    ],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["clips_passed"], 1)
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])
        self.assertEqual(len(router.calls), 1)
        self.assertIn("visual_evidence", router.calls[0][0]["content"])

    def test_vision_disabled_fails_closed_to_review_and_skips_ai_pass(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            router = FakeRouter()
            result = assess_rendered_clips(
                [clip], [candidate_fixture()], {}, router,
                enable_visual_review=False, runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["reason"], "rendered_visual_review_unavailable")
        self.assertEqual(result["clips"][0]["status"], "review")
        self.assertEqual(router.calls, [])

    def test_ai_reject_blocks_quality_pass(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            result = assess_rendered_clips(
                [clip], [candidate_fixture()], {}, FakeRouter(ai_response("reject", 3)),
                enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini",
                    "frames_analyzed": 2, "scenes": [{"description": "visual"}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["clips_rejected"], 1)

    def test_ai_failure_is_review_not_pass(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            result = assess_rendered_clips(
                [clip], [candidate_fixture()], {}, FakeRouter("not json"),
                enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini",
                    "frames_analyzed": 2, "scenes": [{"description": "visual"}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "review")
        self.assertIn("ai_quality_review_unavailable", result["reason"])
        self.assertEqual(result["diagnostics"]["stage"], "independent_ai_review")
        self.assertEqual(len(result["diagnostics"]["clips"]), 1)
        clip_diagnostic = result["diagnostics"]["clips"][0]
        self.assertEqual(clip_diagnostic["index"], 0)
        self.assertEqual(clip_diagnostic["error_type"], "ValueError")
        self.assertIn("not valid JSON", clip_diagnostic["error_message"])
        self.assertEqual(result["clips"][0]["status"], "review")


    def test_ai_review_parser_accepts_fenced_json_without_relaxing_schema(self):
        parsed = _parse_ai_review(" ```json" + chr(10) + ai_response() + chr(10) + "``` ", 1)
        self.assertEqual(parsed[0]["decision"], "pass")
        self.assertEqual(parsed[0]["score"], 9)


    def test_visual_requirement_pass_requires_quote_grounded_in_sampled_frames(self):
        requirements = ["Show the motorcycle before and after painting"]
        prompt_items = [{
            "index": 0,
            "visual_evidence": [{
                "description": "The motorcycle before painting and after painting is shown.",
            }],
        }]
        checks = [{
            "requirement": requirements[0],
            "status": "supported",
            "evidence": "motorcycle before painting and after painting",
        }]
        parsed = _parse_ai_review(
            ai_response(visual_requirement_checks=checks), 1, prompt_items, requirements
        )
        self.assertTrue(parsed[0]["visual_requirements_verified"])
        self.assertFalse(parsed[0]["visual_requirement_failure"])
        bad_checks = [{
            "requirement": requirements[0],
            "status": "supported",
            "evidence": "a red sports car",
        }]
        with self.assertRaisesRegex(ValueError, "not grounded"):
            _parse_ai_review(
                ai_response(visual_requirement_checks=bad_checks), 1, prompt_items, requirements
            )

    def test_visual_requirement_not_supported_fails_quality_gate(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            requirement = "Show the motorcycle before and after painting"
            router = FakeRouter(ai_response(visual_requirement_checks=[{
                "requirement": requirement, "status": "not_supported", "evidence": "",
            }]))
            result = assess_rendered_clips(
                [clip], [candidate_fixture()],
                {"strategy": {"campaign_type": "restoration_transformation",
                              "campaign_rules": {"visual_requirements": [requirement]}}},
                router, enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini", "frames_analyzed": max_frames,
                    "scenes": [{"timestamp_seconds": 20, "description": "The finished motorcycle is shown."}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["clips_rejected"], 1)
        self.assertTrue(result["clips"][0]["ai_review"]["visual_requirement_failure"])

    def test_visual_requirement_missing_or_uncertain_fails_closed_to_review(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            requirement = "Show a close-up of the restored engine"
            result = assess_rendered_clips(
                [clip], [candidate_fixture()],
                {"strategy": {"campaign_rules": {"visual_requirements": [requirement]}}},
                FakeRouter(ai_response()), enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini", "frames_analyzed": max_frames,
                    "scenes": [{"timestamp_seconds": 20, "description": "The motorcycle is shown from a distance."}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "review")
        self.assertIn("ai_quality_review_unavailable", result["reason"])

    def test_ai_review_repairs_one_malformed_response_then_validates(self):
        with tempfile.TemporaryDirectory() as td:
            clip = clip_fixture(Path(td) / "clip.mp4")
            router = SequenceRouter(["not json", ai_response()])
            result = assess_rendered_clips(
                [clip], [candidate_fixture()], {}, router,
                enable_visual_review=True,
                vision_analyzer=lambda path, max_frames: {
                    "status": "success", "provider": "gemini",
                    "frames_analyzed": 2, "scenes": [{"description": "visual"}],
                },
                runner=fake_runner_factory(),
            )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["ai_review_attempts"], 2)
        self.assertEqual(len(router.calls), 2)
        self.assertIn("FORMAT REPAIR REQUIRED", router.calls[1][0]["content"])

    def test_failed_render_never_reaches_ai_router(self):
        router = FakeRouter()
        result = assess_rendered_clips(
            [{"ok": False, "filename": "broken.mp4"}], [], {}, router,
        )
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(router.calls, [])


if __name__ == "__main__":
    unittest.main()
