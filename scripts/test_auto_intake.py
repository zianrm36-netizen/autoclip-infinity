from __future__ import annotations

import json
import sys
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stdout

from scripts import auto_intake


class IntakeLedgerTests(unittest.TestCase):
    def test_whisper_auto_language_uses_none_and_cleans_temporary_audio(self):
        calls = {}

        class FakeWhisperModel:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, audio_path, **kwargs):
                calls.update(kwargs)
                segment = SimpleNamespace(text="hello", start=0.0, end=1.0)
                info = SimpleNamespace(language="id", language_probability=0.99)
                return [segment], info

        def fake_ffmpeg(command, timeout):
            Path(command[-1]).write_bytes(b"temporary wav")
            return SimpleNamespace(stdout="", stderr="")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            video = root / "source.mp4"
            video.touch()
            output = root / "out"
            output.mkdir()
            fake_module = SimpleNamespace(WhisperModel=FakeWhisperModel)
            with patch.dict(sys.modules, {"faster_whisper": fake_module}), patch.object(
                auto_intake, "run", side_effect=fake_ffmpeg
            ):
                auto_intake.transcribe(video, output, "auto")
            self.assertIsNone(calls["language"])
            self.assertFalse((output / "audio.wav").exists())
            report = json.loads((output / "whisper_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["language"], "id")

    def test_ffmpeg_failure_removes_partial_temporary_audio(self):
        class UnusedWhisperModel:
            def __init__(self, *args, **kwargs):
                pass

        def failing_ffmpeg(command, timeout):
            Path(command[-1]).write_bytes(b"partial wav")
            raise RuntimeError("simulated FFmpeg failure")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            video = root / "source.mp4"
            video.touch()
            output = root / "out"
            output.mkdir()
            fake_module = SimpleNamespace(WhisperModel=UnusedWhisperModel)
            with patch.dict(sys.modules, {"faster_whisper": fake_module}), patch.object(
                auto_intake, "run", side_effect=failing_ffmpeg
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated FFmpeg failure"):
                    auto_intake.transcribe(video, output, "auto")
            self.assertFalse((output / "audio.wav").exists())

    def test_whisper_failure_still_removes_temporary_audio(self):
        class FailingWhisperModel:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, audio_path, **kwargs):
                raise ValueError("simulated Whisper failure")

        def fake_ffmpeg(command, timeout):
            Path(command[-1]).write_bytes(b"temporary wav")
            return SimpleNamespace(stdout="", stderr="")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            video = root / "source.mp4"
            video.touch()
            output = root / "out"
            output.mkdir()
            fake_module = SimpleNamespace(WhisperModel=FailingWhisperModel)
            with patch.dict(sys.modules, {"faster_whisper": fake_module}), patch.object(
                auto_intake, "run", side_effect=fake_ffmpeg
            ):
                with self.assertRaisesRegex(ValueError, "simulated Whisper failure"):
                    auto_intake.transcribe(video, output, "auto")
            self.assertFalse((output / "audio.wav").exists())

    def test_state_round_trip_is_atomic_and_schema_checked(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state" / "processed.json"
            state = {"schema_version": 1, "updated_at": None, "files": {"abc": {"status": "completed"}}}
            auto_intake.write_state(path, state)
            restored = auto_intake.read_state(path)
            self.assertEqual(restored["files"]["abc"]["status"], "completed")
            self.assertIsNotNone(restored["updated_at"])
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_invalid_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "processed.json"
            path.write_text('{"schema_version":99,"files":{}}', encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "schema is invalid"):
                auto_intake.read_state(path)

    def test_drive_identity_and_metadata_define_stable_source_key(self):
        base = {
            "drive_id": "drive-id-1",
            "name": "clip.mp4",
            "size_bytes": 100,
            "modified_at": "2026-12-27T00:00:00Z",
            "remote_hash": "md5-one",
        }
        self.assertEqual(auto_intake.source_key(base), auto_intake.source_key(dict(base)))
        changed = {**base, "size_bytes": 101}
        self.assertNotEqual(auto_intake.source_key(base), auto_intake.source_key(changed))
        replaced = {**base, "drive_id": "drive-id-2"}
        self.assertNotEqual(auto_intake.source_key(base), auto_intake.source_key(replaced))
        changed_hash = {**base, "remote_hash": "md5-two"}
        self.assertNotEqual(auto_intake.source_key(base), auto_intake.source_key(changed_hash))

    def test_completed_and_retry_exhausted_sources_are_skipped(self):
        first = {"drive_id": "1", "name": "a.mp4", "size_bytes": 10, "modified_at": "t1"}
        second = {"drive_id": "2", "name": "b.mov", "size_bytes": 20, "modified_at": "t2"}
        state = {
            "schema_version": 1,
            "updated_at": None,
            "files": {
                auto_intake.source_key(first): {"status": "completed", "attempt_count": 1},
                auto_intake.source_key(second): {"status": "failed", "attempt_count": 2},
            },
        }
        selected, key = auto_intake.choose_candidate([first, second], state, 2)
        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertEqual(state["files"][auto_intake.source_key(second)]["status"], "retry_exhausted")

    def test_same_drive_object_and_sha256_are_deduplicated(self):
        item = {"drive_id": "same-drive-id", "name": "renamed.mp4", "size_bytes": 30, "modified_at": "t2"}
        state = {
            "schema_version": 1,
            "updated_at": None,
            "files": {
                "old-key": {
                    "drive_id": "same-drive-id",
                    "name": "original.mp4",
                    "status": "completed",
                    "source_sha256": "a" * 64,
                    "job_id": "AUTO-previous",
                }
            },
        }
        duplicate = auto_intake.completed_duplicate(state, item, "a" * 64, "new-key")
        self.assertEqual(duplicate["job_id"], "AUTO-previous")
        self.assertIsNone(auto_intake.completed_duplicate(state, item, "b" * 64, "new-key"))

    def test_completed_duplicate_can_fall_back_to_remote_checksum(self):
        item = {"drive_id": "", "remote_hash": "same-md5", "name": "renamed.mp4"}
        state = {
            "schema_version": 1,
            "updated_at": None,
            "files": {
                "old-key": {
                    "drive_id": "",
                    "remote_hash": "same-md5",
                    "name": "original.mp4",
                    "status": "completed",
                    "source_sha256": "a" * 64,
                }
            },
        }
        self.assertIsNotNone(auto_intake.completed_duplicate(state, item, "a" * 64, "new-key"))

    def test_failed_source_is_eligible_for_only_one_more_attempt(self):
        item = {"drive_id": "3", "name": "retry.mp4", "size_bytes": 30, "modified_at": "t3"}
        key = auto_intake.source_key(item)
        state = {"schema_version": 1, "updated_at": None, "files": {key: {"status": "failed", "attempt_count": 1}}}
        selected, selected_key = auto_intake.choose_candidate([item], state, 2)
        self.assertEqual(selected, item)
        self.assertEqual(selected_key, key)

    def test_scan_only_reports_eligibility_without_claiming_attempt(self):
        item = {"drive_id": "scan-1", "name": "scan.mp4", "size_bytes": 100, "modified_at": "t"}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "processed.json"
            output = io.StringIO()
            with patch.object(auto_intake, "list_input_files", return_value=[item]), redirect_stdout(output):
                result = auto_intake.scan_only(path, 2)
            state = auto_intake.read_state(path)
        self.assertEqual(result, 0)
        self.assertIn("INTAKE_SCAN_ELIGIBLE=true", output.getvalue())
        self.assertEqual(state["files"], {})
        self.assertIsNone(state["updated_at"])
        self.assertFalse(path.exists())


    def test_scan_only_does_not_persist_retry_exhausted_ledger_changes(self):
        item = {"drive_id": "scan-retry", "name": "retry.mp4", "size_bytes": 100, "modified_at": "t"}
        key = auto_intake.source_key(item)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "processed.json"
            original = {
                "schema_version": 1, "updated_at": "before",
                "files": {key: {"status": "failed", "attempt_count": 2}},
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            output = io.StringIO()
            with patch.object(auto_intake, "list_input_files", return_value=[item]), redirect_stdout(output):
                result = auto_intake.scan_only(path, 2)
            persisted = auto_intake.read_state(path)
        self.assertEqual(result, 0)
        self.assertIn("INTAKE_SCAN_ELIGIBLE=false", output.getvalue())
        self.assertEqual(persisted["files"][key]["status"], "failed")
        self.assertEqual(persisted["updated_at"], "before")

    def test_exact_input_match_never_selects_a_different_filename(self):
        files = [
            {"name": "first.mp4", "size_bytes": 10},
            {"name": "second.mov", "size_bytes": 20},
        ]
        self.assertEqual(auto_intake.exact_input_match(files, "second.mov"), [files[1]])
        self.assertEqual(auto_intake.exact_input_match(files, "missing.mp4"), [])
        with self.assertRaisesRegex(ValueError, "exact filename"):
            auto_intake.exact_input_match(files, "../second.mov")
        with self.assertRaisesRegex(ValueError, "exact filename"):
            auto_intake.exact_input_match(files, "folder\\\\second.mov")

    def test_processing_requires_explicit_consent_and_exact_filename(self):
        with tempfile.TemporaryDirectory() as temporary:
            state_path = Path(temporary) / "processed.json"
            stderr = io.StringIO()
            with patch.object(sys, "argv", ["auto_intake", "--state-file", str(state_path)]), \\
                 patch.object(auto_intake, "list_input_files") as listing, redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as caught:
                    auto_intake.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--confirm-processing", stderr.getvalue())
            listing.assert_not_called()

            stderr = io.StringIO()
            with patch.object(
                sys, "argv",
                ["auto_intake", "--state-file", str(state_path), "--confirm-processing"],
            ), redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as caught:
                    auto_intake.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--video-file", stderr.getvalue())

    def test_process_one_refuses_to_fall_back_to_another_input_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state_path = root / "processed.json"
            state_path.write_text(
                json.dumps({"schema_version": 1, "updated_at": None, "files": {}}),
                encoding="utf-8",
            )
            other = {"drive_id": "other", "name": "other.mp4", "size_bytes": 10, "modified_at": "t"}
            with patch.object(auto_intake, "list_input_files", return_value=[other]), \\
                 patch.object(auto_intake, "run") as command:
                with self.assertRaisesRegex(RuntimeError, "Exact Drive INPUT file not found"):
                    auto_intake.process_one(state_path, root / "work", "auto", 2, "wanted.mp4")
            command.assert_not_called()

    def test_listing_skips_unsafe_unsupported_and_duplicate_names(self):
        entries = [
            {"Name": "good.mp4", "Path": "good.mp4", "Size": 100, "ID": "1", "ModTime": "t1"},
            {"Name": "duplicate.mp4", "Path": "duplicate.mp4", "Size": 100, "ID": "2"},
            {"Name": "duplicate.mp4", "Path": "duplicate.mp4", "Size": 100, "ID": "3"},
            {"Name": "notes.txt", "Path": "notes.txt", "Size": 100, "ID": "4"},
            {"Name": "../escape.mp4", "Path": "../escape.mp4", "Size": 100, "ID": "5"},
            {"Name": "nested.mp4", "Path": "folder/nested.mp4", "Size": 100, "ID": "6"},
            {"Name": "empty.mp4", "Path": "empty.mp4", "Size": 0, "ID": "7"},
            {"Name": "unstable.mp4", "Path": "unstable.mp4", "Size": 100},
        ]
        fake = SimpleNamespace(stdout=json.dumps(entries))
        with patch.object(auto_intake, "run", return_value=fake):
            result = auto_intake.list_input_files()
        self.assertEqual([item["name"] for item in result], ["good.mp4"])


if __name__ == "__main__":
    unittest.main()
