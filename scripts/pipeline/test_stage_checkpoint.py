from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.pipeline.stage_checkpoint import (
    load_harp_checkpoint,
    save_harp_checkpoint,
)


class TestHarpCheckpointSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "harp_analysis.json"
        self.payload = {
            "candidates": [{"category": "HOOK"}],
            "sequences": [],
            "story_report": {"analyzer_version": "3.3"},
        }
        self.identity = {
            "task_id": "task-1",
            "job_id": "job-1",
            "source_sha256": "a" * 64,
            "transcript_sha256": "b" * 64,
            "analyzer_version": "3.3",
        }

    def test_round_trip_requires_identity_and_digest(self):
        save_harp_checkpoint(self.path, self.payload, **self.identity)
        restored = load_harp_checkpoint(self.path, **self.identity)
        self.assertEqual(restored, self.payload)
        wrong_identity = dict(self.identity, source_sha256="c" * 64)
        self.assertIsNone(load_harp_checkpoint(self.path, **wrong_identity))

    def test_symlinked_checkpoint_is_rejected(self):
        outside = self.root / "outside.json"
        # A valid payload at the target must still not be read through a link.
        save_harp_checkpoint(outside, self.payload, **self.identity)
        self.path.symlink_to(outside)
        self.assertIsNone(load_harp_checkpoint(self.path, **self.identity))

    def test_corrupt_payload_digest_is_rejected(self):
        save_harp_checkpoint(self.path, self.payload, **self.identity)
        envelope = json.loads(self.path.read_text(encoding="utf-8"))
        envelope["payload"]["candidates"].append({"category": "PAYOFF"})
        self.path.write_text(json.dumps(envelope), encoding="utf-8")
        self.assertIsNone(load_harp_checkpoint(self.path, **self.identity))

    def test_non_file_checkpoint_is_rejected(self):
        directory = self.root / "checkpoint-dir"
        directory.mkdir()
        self.assertIsNone(load_harp_checkpoint(directory, **self.identity))


if __name__ == "__main__":
    unittest.main()
