"""End-to-end integration test for AI editorial discovery -> verification -> real FFmpeg render.

Uses a generated local fixture and a deterministic verifier stub. No network,
Google Drive, Bridge, queue, or production resources are accessed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import full_pipeline as FP
from scripts.pipeline.adaptive_quality_control import assess_rendered_clips as run_quality_control
from scripts.pipeline.upload_eligibility import UploadEligibilityError, validate_upload_report


class BriefRouter:
    def route_call(self, messages):
        return SimpleNamespace(
            ok=True,
            content=json.dumps({
                "campaign_rules": {
                    "must_include": ["Kali ini"],
                    "must_avoid": ["paling murah"],
                    "visual_requirements": ["Tampilkan perubahan yang terlihat"],
                    "required_cta": "",
                    "required_hashtags": ["#adv150"],
                    "platform": "tiktok",
                    "max_clip_duration_seconds": 50,
                },
                "unresolved_items": [],
                "rule_evidence": [
                    {"field": "must_include", "value": "Kali ini", "quote": "Wajib sebut Kali ini"},
                    {"field": "must_avoid", "value": "paling murah", "quote": "Hindari klaim paling murah"},
                    {"field": "visual_requirements", "value": "Tampilkan perubahan yang terlihat", "quote": "Tampilkan perubahan yang terlihat"},
                    {"field": "required_hashtags", "value": "#adv150", "quote": "Hashtag #adv150"},
                    {"field": "platform", "value": "tiktok", "quote": "Platform TikTok"},
                    {"field": "max_clip_duration_seconds", "value": 50, "quote": "Durasi maksimal 50 detik"},
                ],
            }),
        )


class UnresolvedBriefRouter(BriefRouter):
    def route_call(self, messages):
        response = super().route_call(messages)
        parsed = json.loads(response.content)
        parsed["unresolved_items"] = ["Batas durasi tidak terbaca dengan jelas"]
        return SimpleNamespace(ok=True, content=json.dumps(parsed))


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "FFmpeg and FFprobe are required for the real-render integration test",
)
class TestFullPipelineRealRenderIntegration(unittest.TestCase):
    def test_ai_editorial_candidate_renders_and_passes_media_probe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            video = root / "synthetic-source.mp4"
            transcript = root / "transcript.srt"
            output = root / "output"

            # Create a short synthetic video with audio; never uses user media.
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24",
                    "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=44100",
                    "-t", "32", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(video),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            transcript.write_text(
                "1\n00:00:01,000 --> 00:00:03,000\n"
                "Kali ini kita bandingkan hasil restorasi ini.\n\n"
                "2\n00:00:03,500 --> 00:00:05,000\n"
                "Tapi kondisinya masih rusak.\n\n"
                "3\n00:00:06,000 --> 00:00:09,000\n"
                "Apa yang sebenarnya terjadi?\n\n"
                "4\n00:00:09,000 --> 00:00:13,000\n"
                "Kita belum tahu bagaimana hasil akhirnya.\n\n"
                "5\n00:00:14,000 --> 00:00:16,000\n"
                "Inilah hasil pengecatan motor.\n\n"
                "6\n00:00:29,000 --> 00:00:31,000\n"
                "Hasil akhirnya keren banget.\n",
                encoding="utf-8",
            )

            candidate = {
                "tipe": "ai_editorial",
                "editorial_framework": "AI_EDITORIAL_1.0",
                "category": "HOOK",
                "start": 1.0,
                "end": 31.5,
                "start_seconds": 1.0,
                "end_seconds": 31.5,
                "duration_seconds": 30.5,
                "rule_score": 80,
                "average_score": 80,
                "editorial_score": 8.0,
                "loop_connected": False,
                "attention_max_gap_seconds": 1.0,
                "reveal_position_ratio": 13 / 30.5,
                "evidence": "Kali ini kita bandingkan hasil restorasi ini. Tapi kondisinya masih rusak. Apa yang sebenarnya terjadi? Kita belum tahu bagaimana hasil akhirnya. Inilah hasil pengecatan motor. Hasil akhirnya keren banget.",
                "segmen": {
                    "hook": {"start": 1.0, "end": 3.0, "teks": "Kali ini kita bandingkan hasil restorasi ini.", "skor": 8.0, "sentence_boundary": True},
                    "attention": {"start": 3.0, "end": 14.0, "teks": "Tapi kondisinya masih rusak. Apa yang sebenarnya terjadi? Kita belum tahu bagaimana hasil akhirnya.", "skor": 8.0, "sentence_boundary": True},
                    "reveal": {"start": 14.0, "end": 16.0, "teks": "Inilah hasil pengecatan motor.", "skor": 8.0, "sentence_boundary": True},
                    "payoff": {"start": 29.0, "end": 31.0, "teks": "Hasil akhirnya keren banget.", "skor": 8.0, "sentence_boundary": True},
                },
            }

            def verify(candidates, router, min_confidence=7):
                verified = [
                    {
                        **item,
                        "ai_verified": True,
                        "ai_confidence": 9,
                        "ai_reason": "deterministic integration stub",
                    }
                    for item in candidates
                ]
                return {
                    "ai_verified": True,
                    "ai_provider_used": "integration-test",
                    "ai_confidence_threshold": min_confidence,
                    "candidates_before": len(candidates),
                    "candidates_after": len(verified),
                    "verified_candidates": verified,
                    "rejected_candidates": [],
                    "fallback_reason": None,
                }

            class QualityRouter:
                def route_call(self, messages):
                    return type("Response", (), {
                        "ok": True,
                        "content": json.dumps({"results": [{
                            "index": 0, "score": 9, "decision": "pass",
                            "campaign_alignment": True, "story_coherence": True,
                            "text_evidence_alignment": True, "visual_alignment": True,
                            "visual_requirement_checks": [{
                                "requirement": "Tampilkan perubahan yang terlihat",
                                "status": "supported",
                                "evidence": "perubahan yang terlihat pada motor",
                            }],
                            "issues": [], "recommendations": [],
                        }]}),
                    })()

            def quality_review(clips, candidates, campaign_result, router):
                return run_quality_control(
                    clips, candidates, campaign_result, QualityRouter(),
                    enable_visual_review=True,
                    vision_analyzer=lambda path, max_frames: {
                        "status": "success", "provider": "synthetic-test",
                        "frames_analyzed": max_frames,
                        "scenes": [{"timestamp_seconds": 7.0, "description": "Tampilkan perubahan yang terlihat pada motor."}],
                    },
                )

            discovery = {
                "status": "success", "ai_verified": True, "candidates": [candidate],
                "rejected_candidates": [], "candidates_before": 1, "candidates_after": 1,
                "ai_provider_used": "integration-test", "fallback_reason": None,
                "execution_authorized": False, "drive_write_authorized": False,
            }
            producer_blueprint = {
                "schema_version": 1,
                "campaign_type": "restoration_transformation",
                "target_audience": "Penonton otomotif",
                "objective": "Menunjukkan perubahan yang terlihat",
                "creative_concept": "Before and after berbasis bukti",
                "campaign_rules": {
                    "must_include": ["hasil restorasi"],
                    "must_avoid": ["paling murah"],
                    "required_cta": "",
                    "required_hashtags": ["#restorasi", "#honda"],
                    "platform": "tiktok",
                    "max_clip_duration_seconds": 40,
                },
                "clips": [{
                    "clip_id": "CLIP_01",
                    "category": "HOOK",
                    "start_seconds": 1.0,
                    "end_seconds": 3.0,
                    "hook": "Kali ini kita bandingkan hasil restorasi ini",
                    "story_beat": "Tampilkan perubahan kondisi motor",
                    "on_screen_text": "HASIL RESTORASI",
                    "text_placement": "upper_third",
                    "visual_direction": "Fokus pada perubahan yang terlihat",
                    "subtitle_style": "bold",
                    "cta": "",
                    "evidence": "Kali ini kita bandingkan hasil restorasi ini.",
                }],
            }
            with patch.object(FP, "discover_candidates", return_value=discovery), patch.object(
                FP, "verify_candidates", side_effect=verify
            ), patch.object(FP, "assess_rendered_clips", side_effect=quality_review):
                report = FP.run_pipeline(
                    video, transcript, output, router=BriefRouter(),
                    job_id="REAL-RENDER-INTEGRATION",
                    producer_blueprint=producer_blueprint,
                    campaign_brief_text="Wajib sebut Kali ini. Hindari klaim paling murah. Tampilkan perubahan yang terlihat. Hashtag #adv150. Platform TikTok. Durasi maksimal 50 detik.",
                )

            self.assertEqual(report["status"], "completed", report["errors"])
            self.assertTrue(report["ai_verified"])
            self.assertEqual(report["counts"]["clips_rendered"], 1)
            self.assertEqual(report["counts"]["clips_failed"], 0)
            self.assertEqual(report["quality_control_status"], "passed")
            self.assertEqual(report["counts"]["quality_passed"], 1)
            self.assertEqual(report["producer_blueprint_status"], "validated")
            self.assertEqual(report["campaign_compliance_status"], "passed_after_post_render_qc")
            self.assertEqual(report["campaign_brief_status"], "parsed")
            self.assertEqual(report["campaign_rules_source"], "brief_and_blueprint")
            self.assertEqual(report["counts"]["campaign_compliant"], 1)

            report_path = output / "pipeline_report.json"
            story_path = output / "story_candidates.json"
            verified_path = output / "verified_candidates.json"
            quality_path = output / "quality_control.json"
            compliance_path = output / "campaign_compliance.json"
            caption_path = output / "campaign_caption.txt"
            brief_rules_path = output / "campaign_brief_rules.json"
            clip_path = output / "clips" / report["clips"][0]["filename"]
            for artifact in (report_path, story_path, verified_path, quality_path, compliance_path, caption_path, brief_rules_path, clip_path):
                self.assertTrue(artifact.is_file(), f"missing artifact: {artifact}")

            persisted = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["status"], "completed")
            self.assertEqual(persisted["job_id"], "REAL-RENDER-INTEGRATION")
            self.assertEqual(persisted["campaign_compliance"]["status"], "passed_after_post_render_qc")
            self.assertIn("#restorasi", caption_path.read_text(encoding="utf-8"))
            self.assertIn("#adv150", caption_path.read_text(encoding="utf-8"))

            # A mandatory campaign phrase absent from source and overlays must block rendering.
            rejected_blueprint = json.loads(json.dumps(producer_blueprint))
            rejected_blueprint["campaign_rules"]["must_include"] = ["Klaim yang tidak ada di sumber"]
            blocked_output = root / "blocked-output"
            with patch.object(FP, "discover_candidates", return_value=discovery), patch.object(
                FP, "verify_candidates", side_effect=verify
            ), patch.object(FP, "render_all") as blocked_render, patch.object(
                FP, "assess_rendered_clips", side_effect=quality_review
            ):
                blocked = FP.run_pipeline(
                    video, transcript, blocked_output, router=BriefRouter(),
                    job_id="CAMPAIGN-COMPLIANCE-BLOCK",
                    producer_blueprint=rejected_blueprint,
                    campaign_brief_text=(
                        "Wajib sebut Kali ini. Hindari klaim paling murah. "
                        "Tampilkan perubahan yang terlihat. Hashtag #adv150. "
                        "Platform TikTok. Durasi maksimal 50 detik."
                    ),
                )
            self.assertEqual(blocked["status"], "campaign_compliance_blocked", blocked)
            self.assertEqual(blocked["campaign_compliance_status"], "rejected")
            blocked_render.assert_not_called()

            # Ambiguous brief requirements are reported and block rendering.
            review_output = root / "review-output"
            with patch.object(FP, "render_all") as review_render:
                needs_review = FP.run_pipeline(
                    video, transcript, review_output, router=UnresolvedBriefRouter(),
                    job_id="CAMPAIGN-BRIEF-REVIEW",
                    producer_blueprint=producer_blueprint,
                    campaign_brief_text=(
                        "Wajib sebut Kali ini. Hindari klaim paling murah. "
                        "Tampilkan perubahan yang terlihat. Hashtag #adv150. "
                        "Platform TikTok. Durasi maksimal 50 detik."
                    ),
                )
            self.assertEqual(needs_review["status"], "campaign_brief_needs_review")
            self.assertEqual(needs_review["campaign_brief_status"], "needs_review")
            review_render.assert_not_called()

            # Final release contract: a completed, AI-verified, QC-passed synthetic
            # render is eligible; the same report must fail closed if QC is downgraded.
            publication = validate_upload_report(persisted)
            self.assertTrue(publication["eligible"])
            self.assertEqual(publication["quality_control"], "passed")
            downgraded = json.loads(json.dumps(persisted))
            downgraded["quality_control"]["status"] = "review"
            with self.assertRaisesRegex(UploadEligibilityError, "quality control"):
                validate_upload_report(downgraded)

            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height", "-of", "json",
                    str(clip_path),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            streams = json.loads(probe.stdout)["streams"]
            self.assertEqual(len(streams), 1)
            self.assertEqual((streams[0]["width"], streams[0]["height"]), (720, 1280))

            # Decode the entire rendered clip, not just its container header.
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(clip_path), "-f", "null", "-"],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )


if __name__ == "__main__":
    unittest.main()
