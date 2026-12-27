from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.pipeline.stage_cache import StageCache


class TestStageCache(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.identity = {
            "job_id": "job-1",
            "source_sha256": "a" * 64,
            "transcript_sha256": "b" * 64,
            "analyzer_version": "AI_EDITORIAL_1.0",
        }
        self.cache = StageCache(save_dir=self.root / "cache", identity=self.identity)

    def test_round_trip_and_version_identity(self):
        payload = {"candidates": [{"start_seconds": 1.0}], "status": "success"}
        self.cache.save("editorial", "v1", payload)
        self.assertEqual(self.cache.load("editorial", "v1"), payload)
        self.assertIsNone(self.cache.load("editorial", "v2"))
        other = StageCache(
            save_dir=self.root / "cache",
            identity={**self.identity, "source_sha256": "c" * 64},
        )
        self.assertIsNone(other.load("editorial", "v1"))

    def test_tampered_payload_is_rejected(self):
        self.cache.save("visual", "v1", {"scenes": []})
        path = self.root / "cache" / "visual.json"
        envelope = json.loads(path.read_text(encoding="utf-8"))
        envelope["payload"]["scenes"].append({"description": "tampered"})
        path.write_text(json.dumps(envelope), encoding="utf-8")
        self.assertIsNone(self.cache.load("visual", "v1"))

    def test_symlink_is_rejected(self):
        outside = self.root / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        cache_dir = self.root / "cache"
        cache_dir.mkdir()
        (cache_dir / "visual.json").symlink_to(outside)
        self.assertIsNone(self.cache.load("visual", "v1"))

    def test_disabled_cache_is_noop(self):
        cache = StageCache(save_dir=None, identity=self.identity)
        self.assertFalse(cache.enabled)
        self.assertIsNone(cache.load("visual", "v1"))
        self.assertIsNone(cache.save("visual", "v1", {"scenes": []}))

    def test_invalid_stage_name_rejected(self):
        with self.assertRaisesRegex(ValueError, "stage cache name"):
            self.cache.save("../outside", "v1", {})


if __name__ == "__main__":
    unittest.main()
