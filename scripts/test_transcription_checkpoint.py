from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.transcription_checkpoint import (
    restore_transcription_checkpoint,
    write_transcription_checkpoint,
)


class TestCheckpointPathSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.srt = self.root / "transcript.srt"
        self.txt = self.root / "transcript.txt"
        self.srt.write_text("1\\n00:00:00,000 --> 00:00:01,000\\nhello\\n", encoding="utf-8")
        self.txt.write_text("hello\\n", encoding="utf-8")
        self.source_sha256 = "a" * 64

    def test_valid_job_id_is_accepted(self):
        result = write_transcription_checkpoint(
            self.root / "checkpoints", "task-1", "job_1-abc.2",
            self.source_sha256, "id", self.srt, self.txt,
        )
        self.assertEqual(result.name, "job_1-abc.2")
        self.assertEqual(
            {item.name for item in result.iterdir()},
            {"transcript.srt", "transcript.txt", "checkpoint.json"},
        )
        self.assertTrue(restore_transcription_checkpoint(
            self.root / "checkpoints", "task-1", "job_1-abc.2",
            self.source_sha256, "id", self.root / "restored.srt",
            self.root / "restored.txt",
        ))

    def test_path_traversal_job_ids_are_rejected(self):
        for job_id in ("../escape", "..", ".", "nested/job", r"nested\\job", "/tmp/escape"):
            with self.subTest(job_id=job_id):
                with self.assertRaises(ValueError):
                    write_transcription_checkpoint(
                        self.root / "checkpoints", "task-1", job_id,
                        self.source_sha256, "id", self.srt, self.txt,
                    )

    def test_restore_rejects_path_traversal_job_id(self):
        with self.assertRaises(ValueError):
            restore_transcription_checkpoint(
                self.root / "checkpoints", "task-1", "../escape",
                self.source_sha256, "id", self.root / "out.srt",
                self.root / "out.txt",
            )

    def test_restore_rejects_symlinked_checkpoint_file(self):
        checkpoint_root = self.root / "checkpoints"
        checkpoint = write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )
        transcript = checkpoint / "transcript.srt"
        transcript.unlink()
        transcript.symlink_to(self.srt)
        restored = restore_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "out.srt", self.root / "out.txt",
        )
        self.assertFalse(restored)

    def test_restore_does_not_follow_preplanted_temporary_symlink(self):
        checkpoint_root = self.root / "checkpoints"
        write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )
        outside = self.root / "outside.txt"
        outside.write_text("do not overwrite", encoding="utf-8")
        planted = self.root / "restored.srt.checkpoint-tmp"
        planted.symlink_to(outside)

        self.assertTrue(restore_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "restored.srt", self.root / "restored.txt",
        ))
        self.assertEqual(outside.read_text(encoding="utf-8"), "do not overwrite")
        self.assertTrue(planted.is_symlink())

    def test_write_rejects_symlinked_source_file(self):
        linked_srt = self.root / "linked.srt"
        linked_srt.symlink_to(self.srt)
        with self.assertRaises(ValueError):
            write_transcription_checkpoint(
                self.root / "checkpoints", "task-1", "job-1",
                self.source_sha256, "id", linked_srt, self.txt,
            )

    def test_write_and_restore_reject_symlinked_checkpoint_root(self):
        real_root = self.root / "real-checkpoints"
        real_root.mkdir()
        linked_root = self.root / "linked-checkpoints"
        linked_root.symlink_to(real_root, target_is_directory=True)

        with self.assertRaises(ValueError):
            write_transcription_checkpoint(
                linked_root, "task-1", "job-1",
                self.source_sha256, "id", self.srt, self.txt,
            )
        self.assertFalse(restore_transcription_checkpoint(
            linked_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "out.srt", self.root / "out.txt",
        ))

    def test_write_rejects_symlinked_target_directory(self):
        checkpoint_root = self.root / "checkpoints"
        checkpoint_root.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (checkpoint_root / "job-1").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            write_transcription_checkpoint(
                checkpoint_root, "task-1", "job-1",
                self.source_sha256, "id", self.srt, self.txt,
            )


if __name__ == "__main__":
    unittest.main()
