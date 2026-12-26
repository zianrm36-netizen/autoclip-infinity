"""Tests for the shared full-pipeline source preflight."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.source_preflight import validate_local_source, validate_remote_source


class SourcePreflightTests(unittest.TestCase):
    def test_remote_source_checks_capacity_for_exact_input_file(self):
        with patch(
            "scripts.source_preflight.ensure_local_space_for_source",
            return_value=(8 * 1024**3, 12345),
        ) as capacity:
            result = validate_remote_source("gdrive:INPUT/source video.mp4")
        capacity.assert_called_once_with("gdrive:INPUT/source video.mp4")
        self.assertEqual(result["status"], "capacity_ready")
        self.assertEqual(result["source_file"], "source video.mp4")
        self.assertEqual(result["size_bytes"], 12345)

    def test_remote_capacity_diagnostics_do_not_pollute_json_stdout(self):
        stdout = io.StringIO()
        stderr = io.StringIO()

        def capacity_check(remote_path):
            print("+ (timeout=120s) rclone lsjson --stat", remote_path)
            return (8 * 1024**3, 12345)

        with patch(
            "scripts.source_preflight.ensure_local_space_for_source",
            side_effect=capacity_check,
        ):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                result = validate_remote_source("gdrive:INPUT/source.mp4")

        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("rclone lsjson", stderr.getvalue())
        self.assertEqual(result["status"], "capacity_ready")

    def test_remote_source_rejects_paths_outside_input_or_nested_paths(self):
        invalid = (
            "gdrive:OUTPUT/source.mp4",
            "gdrive:INPUT/../secret.mp4",
            "gdrive:INPUT/folder/source.mp4",
            "gdrive:INPUT/\\\\secret.mp4",
            "source.mp4",
        )
        for remote_path in invalid:
            with self.subTest(remote_path=remote_path):
                with patch("scripts.source_preflight.ensure_local_space_for_source") as capacity:
                    with self.assertRaises(ValueError):
                        validate_remote_source(remote_path)
                capacity.assert_not_called()

    def test_remote_source_rejects_empty_drive_file(self):
        with patch(
            "scripts.source_preflight.ensure_local_space_for_source",
            return_value=(8 * 1024**3, 0),
        ):
            with self.assertRaisesRegex(RuntimeError, "empty"):
                validate_remote_source("gdrive:INPUT/empty.mp4")

    def test_local_source_requires_nonempty_file_and_records_media_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            source.write_bytes(b"sample-video-bytes")
            with patch(
                "scripts.source_preflight.probe_source_media",
                return_value={
                    "status": "valid",
                    "duration_seconds": 12.5,
                    "width": 1920,
                    "height": 1080,
                    "video_codec": "h264",
                    "audio_codec": "aac",
                },
            ) as probe:
                result = validate_local_source(source)
            probe.assert_called_once_with(source.resolve())
            self.assertEqual(result["status"], "valid")
            self.assertEqual(result["source_file"], "source.mp4")
            self.assertEqual(result["size_bytes"], len(b"sample-video-bytes"))
            self.assertEqual(len(result["sha256"]), 64)
            self.assertEqual(result["media"]["duration_seconds"], 12.5)

    def test_local_source_rejects_missing_and_empty_files_before_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.mp4"
            empty = Path(directory) / "empty.mp4"
            empty.write_bytes(b"")
            for source in (missing, empty):
                with self.subTest(source=source), patch(
                    "scripts.source_preflight.probe_source_media"
                ) as probe:
                    with self.assertRaisesRegex(RuntimeError, "missing|empty"):
                        validate_local_source(source)
                    probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
