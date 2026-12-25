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


    def test_restore_rejects_checkpoint_identity_mismatches(self):
        checkpoint_root = self.root / "checkpoints"
        write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )

        mismatches = (
            ("other-task", "job-1", self.source_sha256, "id"),
            ("task-1", "other-job", self.source_sha256, "id"),
            ("task-1", "job-1", "b" * 64, "id"),
            ("task-1", "job-1", self.source_sha256, "en"),
        )
        for index, identity in enumerate(mismatches):
            with self.subTest(identity=identity):
                restored = restore_transcription_checkpoint(
                    checkpoint_root, *identity,
                    self.root / f"mismatch-{index}.srt",
                    self.root / f"mismatch-{index}.txt",
                )
                self.assertFalse(restored)
                self.assertFalse((self.root / f"mismatch-{index}.srt").exists())
                self.assertFalse((self.root / f"mismatch-{index}.txt").exists())

    def test_restore_rejects_transcript_modified_after_checkpoint(self):
        checkpoint_root = self.root / "checkpoints"
        checkpoint = write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )
        (checkpoint / "transcript.srt").write_text(
            "tampered transcript", encoding="utf-8"
        )

        restored = restore_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "tampered.srt", self.root / "tampered.txt",
        )
        self.assertFalse(restored)
        self.assertFalse((self.root / "tampered.srt").exists())
        self.assertFalse((self.root / "tampered.txt").exists())

    def test_restore_rejects_symlinked_checkpoint_metadata(self):
        checkpoint_root = self.root / "checkpoints"
        checkpoint = write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )
        metadata = checkpoint / "checkpoint.json"
        metadata.unlink()
        metadata.symlink_to(self.root / "missing-metadata.json")

        self.assertFalse(restore_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "metadata.srt", self.root / "metadata.txt",
        ))
        self.assertFalse((self.root / "metadata.srt").exists())
        self.assertFalse((self.root / "metadata.txt").exists())

    def test_restore_rejects_malformed_checkpoint_metadata(self):
        checkpoint_root = self.root / "checkpoints"
        checkpoint = write_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1",
            self.source_sha256, "id", self.srt, self.txt,
        )
        (checkpoint / "checkpoint.json").write_text(
            "{not valid json", encoding="utf-8"
        )

        self.assertFalse(restore_transcription_checkpoint(
            checkpoint_root, "task-1", "job-1", self.source_sha256,
            "id", self.root / "malformed.srt", self.root / "malformed.txt",
        ))
        self.assertFalse((self.root / "malformed.srt").exists())
        self.assertFalse((self.root / "malformed.txt").exists())


if __name__ == "__main__":
    unittest.main()
