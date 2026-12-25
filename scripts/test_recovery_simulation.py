from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.cloud_runner import process


class EndToEndRecoverySimulationTests(unittest.TestCase):
    """Exercise the runner's real checkpoint/retry path without Bridge or Drive writes."""

    def test_retry_restores_transcription_checkpoint_after_pipeline_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir = root / "input"
            output_dir = root / "output"
            first_checkpoints = root / "run-1-checkpoints"
            second_checkpoints = root / "run-2-checkpoints"
            restore_dir = root / "restore"
            input_dir.mkdir()
            output_dir.mkdir()

            task = {
                "id": "task-recovery-001",
                "attempt_count": 1,
                "payload": {
                    "video": "fixture.mp4",
                    "job_id": "recovery-job-001",
                    "language": "id",
                    "max_clips": 1,
                },
            }

            class HealthyHeartbeat:
                def check(self):
                    return None

            heartbeat = HealthyHeartbeat()
            transcription_calls = []
            pipeline_calls = []

            def fake_run_command(args, heartbeat=None, timeout=None):
                if args[:2] == ["rclone", "copyto"]:
                    Path(args[-1]).write_bytes(b"deterministic source fixture")

            def fake_transcribe(audio_path, srt_path, txt_path, language, heartbeat=None):
                transcription_calls.append(language)
                srt_path.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\nfixture transcript\n",
                    encoding="utf-8",
                )
                txt_path.write_text("fixture transcript\n", encoding="utf-8")
                return {
                    "model": "large-v3-turbo",
                    "language": language,
                    "language_probability": 1.0,
                    "segment_count": 1,
                    "status": "success",
                }

            def fake_pipeline(**kwargs):
                pipeline_calls.append(kwargs)
                if len(pipeline_calls) == 1:
                    raise TimeoutError("simulated interruption after transcription checkpoint")
                clips_dir = kwargs["output_dir"] / "clips"
                clips_dir.mkdir(parents=True, exist_ok=True)
                (clips_dir / "clip-001.mp4").write_bytes(b"fake rendered clip")
                return {
                    "status": "completed",
                    "counts": {"clips_rendered": 1},
                    "ai_verified": False,
                }

            def fake_capture(args, timeout=None, heartbeat=None):
                return subprocess.CompletedProcess(args, 0, "", "")

            common_patches = [
                patch("scripts.cloud_runner.INPUT", input_dir),
                patch("scripts.cloud_runner.OUTPUT", output_dir),
                patch("scripts.cloud_runner.WORK", root),
                patch("scripts.cloud_runner.ensure_local_space_for_source", return_value=(10**9, 32)),
                patch("scripts.cloud_runner.probe_source_media", return_value={
                    "status": "valid", "duration_seconds": 10.0,
                    "width": 1920, "height": 1080,
                    "video_codec": "h264", "audio_codec": "aac",
                }),
                patch("scripts.cloud_runner.remote_output_exists", return_value=False),
                patch("scripts.cloud_runner.run_capture", side_effect=fake_capture),
                patch("scripts.cloud_runner.run_command", side_effect=fake_run_command),
                patch("scripts.cloud_runner.transcribe", side_effect=fake_transcribe),
                patch("scripts.cloud_runner.build_router", return_value=None),
                patch("scripts.pipeline.full_pipeline.run_pipeline", side_effect=fake_pipeline),
                patch("scripts.cloud_runner.verify_local_clips", return_value=["clip-001.mp4"]),
                patch("scripts.cloud_runner.ensure_drive_space", return_value=(10**9, 16)),
                patch("scripts.cloud_runner.run_command_with_heartbeat"),
                patch("scripts.cloud_runner.verify_drive_upload", return_value=["clip-001.mp4"]),
                patch("scripts.cloud_runner.build_success_manifest", return_value={
                    "schema_version": 1, "task_id": task["id"],
                    "job_id": "recovery-job-001", "source_sha256": "unused",
                    "pipeline_status": "completed", "counts": {"clips_rendered": 1},
                    "ai_verified": False, "files": [{"path": "clips/clip-001.mp4"}],
                }),
                patch("scripts.cloud_runner.publish_success_manifest"),
            ]

            entered = []
            try:
                for item in common_patches:
                    entered.append(item)
                    item.start()

                with (
                    patch("scripts.cloud_runner.CHECKPOINTS", first_checkpoints),
                    patch("scripts.cloud_runner.CHECKPOINT_RESTORE", restore_dir),
                ):
                    with self.assertRaisesRegex(
                        TimeoutError, "simulated interruption after transcription checkpoint"
                    ):
                        process(task, heartbeat)

                self.assertTrue(
                    (first_checkpoints / "recovery-job-001" / "checkpoint.json").is_file(),
                    "the first attempt must persist a complete transcription checkpoint",
                )

                with (
                    patch("scripts.cloud_runner.CHECKPOINTS", second_checkpoints),
                    patch("scripts.cloud_runner.CHECKPOINT_RESTORE", first_checkpoints),
                ):
                    result = process(task, heartbeat)

                self.assertEqual(result["pipeline_status"], "completed")
                self.assertEqual(result["verified_drive_clips"], ["clip-001.mp4"])
                self.assertEqual(
                    len(transcription_calls), 1,
                    "retry must restore the verified transcript instead of transcribing twice",
                )
                self.assertEqual(len(pipeline_calls), 2)
                self.assertTrue(
                    (second_checkpoints / "recovery-job-001" / "checkpoint.json").is_file(),
                    "restored checkpoint must be re-published for chained recovery",
                )
                self.assertTrue(
                    (output_dir / "recovery-job-001" / "PIPELINE" / "whisper_report.json").is_file()
                )
            finally:
                for item in reversed(entered):
                    item.stop()


if __name__ == "__main__":
    unittest.main()
