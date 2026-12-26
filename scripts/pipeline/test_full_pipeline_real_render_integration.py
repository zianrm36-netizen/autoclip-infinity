"""End-to-end integration test for HARP -> AI verification -> real FFmpeg render.

Uses a generated local fixture and a deterministic verifier stub. No network,
Google Drive, Bridge, queue, or production resources are accessed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import full_pipeline as FP


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "FFmpeg and FFprobe are required for the real-render integration test",
)
class TestFullPipelineRealRenderIntegration(unittest.TestCase):
    def test_harp_verified_candidate_renders_and_passes_media_probe(self):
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
                    "-t", "8", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(video),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            transcript.write_text(
                "1\\n00:00:00,000 --> 00:00:07,000\\n"
                "Ini dia hasil akhirnya, proses restorasi dimulai dari awal.\\n",
                encoding="utf-8",
            )

            candidate = {
                "category": "HOOK",
                "start_seconds": 1.0,
                "end_seconds": 5.0,
                "rule_score": 40,
                "evidence": "synthetic integration fixture",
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

            with patch.object(FP, "analyze_segments", return_value=[candidate]), patch.object(
                FP, "verify_candidates", side_effect=verify
            ):
                report = FP.run_pipeline(
                    video,
                    transcript,
                    output,
                    router=object(),
                    job_id="REAL-RENDER-INTEGRATION",
                )

            self.assertEqual(report["status"], "completed", report["errors"])
            self.assertTrue(report["ai_verified"])
            self.assertEqual(report["counts"]["clips_rendered"], 1)
            self.assertEqual(report["counts"]["clips_failed"], 0)

            report_path = output / "pipeline_report.json"
            story_path = output / "story_candidates.json"
            verified_path = output / "verified_candidates.json"
            clip_path = output / "clips" / report["clips"][0]["filename"]
            for artifact in (report_path, story_path, verified_path, clip_path):
                self.assertTrue(artifact.is_file(), f"missing artifact: {artifact}")

            persisted = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["status"], "completed")
            self.assertEqual(persisted["job_id"], "REAL-RENDER-INTEGRATION")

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
