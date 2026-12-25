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


    def _assert_pipeline_failure_blocks_drive_writes(self, pipeline_report, *, qc_failure=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir = root / "input"
            output_dir = root / "output"
            checkpoints = root / "checkpoints"
            restore_dir = root / "restore"
            input_dir.mkdir()
            output_dir.mkdir()

            task = {
                "id": "task-failure-guard-001",
                "attempt_count": 1,
                "payload": {
                    "video": "fixture.mp4",
                    "job_id": "failure-guard-001",
                    "language": "id",
                    "max_clips": 1,
                },
            }

            class HealthyHeartbeat:
                def check(self):
                    return None

            def fake_run_command(args, heartbeat=None, timeout=None):
                if args[:2] == ["rclone", "copyto"]:
                    Path(args[-1]).write_bytes(b"deterministic source fixture")

            def fake_transcribe(audio_path, srt_path, txt_path, language, heartbeat=None):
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

            qc_error = RuntimeError("simulated local QC rejection")
            with (
                patch("scripts.cloud_runner.INPUT", input_dir),
                patch("scripts.cloud_runner.OUTPUT", output_dir),
                patch("scripts.cloud_runner.WORK", root),
                patch("scripts.cloud_runner.CHECKPOINTS", checkpoints),
                patch("scripts.cloud_runner.CHECKPOINT_RESTORE", restore_dir),
                patch("scripts.cloud_runner.ensure_local_space_for_source", return_value=(10**9, 32)),
                patch("scripts.cloud_runner.probe_source_media", return_value={
                    "status": "valid", "duration_seconds": 10.0,
                    "width": 1920, "height": 1080,
                    "video_codec": "h264", "audio_codec": "aac",
                }),
                patch("scripts.cloud_runner.remote_output_exists", return_value=False),
                patch("scripts.cloud_runner.run_command", side_effect=fake_run_command),
                patch("scripts.cloud_runner.transcribe", side_effect=fake_transcribe),
                patch("scripts.cloud_runner.build_router", return_value=None),
                patch("scripts.pipeline.full_pipeline.run_pipeline", return_value=pipeline_report),
                patch(
                    "scripts.cloud_runner.verify_local_clips",
                    side_effect=qc_error if qc_failure else None,
                ) as verify_local,
                patch("scripts.cloud_runner.ensure_drive_space") as drive_space,
                patch("scripts.cloud_runner.run_command_with_heartbeat") as upload,
                patch("scripts.cloud_runner.verify_drive_upload") as verify_upload,
                patch("scripts.cloud_runner.build_success_manifest") as manifest,
                patch("scripts.cloud_runner.publish_success_manifest") as publish_manifest,
            ):
                if qc_failure:
                    with self.assertRaisesRegex(RuntimeError, "simulated local QC rejection"):
                        process(task, HealthyHeartbeat())
                    verify_local.assert_called_once()
                else:
                    with self.assertRaisesRegex(RuntimeError, "Pipeline ended with status: failed"):
                        process(task, HealthyHeartbeat())
                    verify_local.assert_not_called()

                drive_space.assert_not_called()
                upload.assert_not_called()
                verify_upload.assert_not_called()
                manifest.assert_not_called()
                publish_manifest.assert_not_called()

    def test_failed_pipeline_never_attempts_drive_upload(self):
        self._assert_pipeline_failure_blocks_drive_writes({
            "status": "failed",
            "counts": {"clips_rendered": 0},
            "ai_verified": False,
        })

    def test_local_quality_control_failure_never_attempts_drive_upload(self):
        self._assert_pipeline_failure_blocks_drive_writes({
            "status": "completed",
            "counts": {"clips_rendered": 1},
            "ai_verified": False,
        }, qc_failure=True)


    def test_insufficient_local_disk_blocks_source_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir = root / "input", root / "output"
            input_dir.mkdir()
            output_dir.mkdir()
            task = {
                "id": "task-local-capacity-001",
                "payload": {"video": "fixture.mp4", "job_id": "local-capacity-001"},
            }
            capacity_error = RuntimeError("Insufficient local cloud-runner disk space")
            with (
                patch("scripts.cloud_runner.INPUT", input_dir),
                patch("scripts.cloud_runner.OUTPUT", output_dir),
                patch("scripts.cloud_runner.remote_output_exists", return_value=False),
                patch("scripts.cloud_runner.ensure_local_space_for_source", side_effect=capacity_error) as capacity,
                patch("scripts.cloud_runner.run_command") as download,
                patch("scripts.cloud_runner.transcribe") as transcribe,
                patch("scripts.cloud_runner.run_command_with_heartbeat") as upload,
                patch("scripts.cloud_runner.ensure_drive_space") as drive_space,
            ):
                with self.assertRaisesRegex(RuntimeError, "Insufficient local cloud-runner disk space"):
                    process(task, type("Heartbeat", (), {"check": lambda self: None})())
                capacity.assert_called_once()
                download.assert_not_called()
                transcribe.assert_not_called()
                drive_space.assert_not_called()
                upload.assert_not_called()

    def test_insufficient_drive_space_blocks_upload_and_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir = root / "input", root / "output"
            checkpoints, restore_dir = root / "checkpoints", root / "restore"
            input_dir.mkdir()
            output_dir.mkdir()
            task = {
                "id": "task-drive-capacity-001",
                "payload": {
                    "video": "fixture.mp4",
                    "job_id": "drive-capacity-001",
                    "language": "id",
                    "max_clips": 1,
                },
            }

            def fake_run_command(args, heartbeat=None, timeout=None):
                if args[:2] == ["rclone", "copyto"]:
                    Path(args[-1]).write_bytes(b"deterministic source fixture")

            def fake_transcribe(audio_path, srt_path, txt_path, language, heartbeat=None):
                srt_path.write_text(
                    "1\\n00:00:00,000 --> 00:00:01,000\\nfixture transcript\\n",
                    encoding="utf-8",
                )
                txt_path.write_text("fixture transcript\\n", encoding="utf-8")
                return {
                    "model": "large-v3-turbo", "language": language,
                    "language_probability": 1.0, "segment_count": 1, "status": "success",
                }

            capacity_error = RuntimeError("Insufficient Google Drive space")
            with (
                patch("scripts.cloud_runner.INPUT", input_dir),
                patch("scripts.cloud_runner.OUTPUT", output_dir),
                patch("scripts.cloud_runner.WORK", root),
                patch("scripts.cloud_runner.CHECKPOINTS", checkpoints),
                patch("scripts.cloud_runner.CHECKPOINT_RESTORE", restore_dir),
                patch("scripts.cloud_runner.ensure_local_space_for_source", return_value=(10**9, 32)),
                patch("scripts.cloud_runner.probe_source_media", return_value={
                    "status": "valid", "duration_seconds": 10.0,
                    "width": 1920, "height": 1080,
                    "video_codec": "h264", "audio_codec": "aac",
                }),
                patch("scripts.cloud_runner.remote_output_exists", return_value=False),
                patch("scripts.cloud_runner.run_command", side_effect=fake_run_command),
                patch("scripts.cloud_runner.transcribe", side_effect=fake_transcribe),
                patch("scripts.cloud_runner.build_router", return_value=None),
                patch("scripts.pipeline.full_pipeline.run_pipeline", return_value={
                    "status": "completed",
                    "counts": {"clips_rendered": 1},
                    "ai_verified": False,
                }),
                patch("scripts.cloud_runner.verify_local_clips", return_value=["clip-001.mp4"]),
                patch("scripts.cloud_runner.ensure_drive_space", side_effect=capacity_error) as drive_space,
                patch("scripts.cloud_runner.run_command_with_heartbeat") as upload,
                patch("scripts.cloud_runner.verify_drive_upload") as verify_upload,
                patch("scripts.cloud_runner.build_success_manifest") as manifest,
                patch("scripts.cloud_runner.publish_success_manifest") as publish_manifest,
            ):
                with self.assertRaisesRegex(RuntimeError, "Insufficient Google Drive space"):
                    process(task, type("Heartbeat", (), {"check": lambda self: None})())
                drive_space.assert_called_once()
                upload.assert_not_called()
                verify_upload.assert_not_called()
                manifest.assert_not_called()
                publish_manifest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
