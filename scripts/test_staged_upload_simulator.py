"""Fault-injection tests for the local-only staged upload simulator."""
import unittest

from scripts.staged_upload_simulator import (
    MemoryBackend, SafetyError, StagedAttempt, State,
)


class StagedUploadSimulationTests(unittest.TestCase):
    def make_attempt(self, backend=None, attempt_id="try-1"):
        backend = backend or MemoryBackend()
        expected = {"clips/clip-01.mp4": b"clip-one", "report.json": b'{"ok":true}'}
        attempt = StagedAttempt(backend, "job-1", "task-1", attempt_id, expected)
        return backend, attempt

    def ready_to_promote(self, backend=None, attempt_id="try-1"):
        backend, attempt = self.make_attempt(backend, attempt_id)
        attempt.begin()
        for path, data in attempt.expected.items():
            attempt.upload(path, data)
        attempt.finish_upload()
        attempt.verify_staging()
        attempt.publish_manifest()
        return backend, attempt

    def test_01_successful_lifecycle_reconciles_final(self):
        backend, attempt = self.ready_to_promote()
        attempt.promote()
        self.assertEqual(attempt.state, State.FINAL_VERIFIED)
        self.assertEqual(set(backend.under(attempt.final_prefix)),
                         set(attempt.expected) | {"_SUCCESS.json"})

    def test_02_interrupted_upload_never_creates_final(self):
        backend, attempt = self.make_attempt()
        attempt.begin()
        attempt.upload("clips/clip-01.mp4", b"clip-one")
        attempt.finish_upload()
        self.assertFalse(backend.prefix_exists(attempt.final_prefix))
        self.assertEqual(attempt.state, State.UPLOADED_UNVERIFIED)

    def test_03_manifest_cannot_publish_before_verification(self):
        _, attempt = self.make_attempt()
        attempt.begin()
        with self.assertRaises(SafetyError):
            attempt.publish_manifest()

    def test_04_missing_inventory_blocks_verification(self):
        _, attempt = self.make_attempt()
        attempt.begin()
        attempt.upload("clips/clip-01.mp4", b"clip-one")
        attempt.finish_upload()
        with self.assertRaisesRegex(SafetyError, "inventory mismatch"):
            attempt.verify_staging()

    def test_05_checksum_or_size_mismatch_is_rejected_at_upload(self):
        _, attempt = self.make_attempt()
        attempt.begin()
        attempt.upload("clips/clip-01.mp4", b"clip-one")
        attempt.upload("report.json", b'{"ok":true}')
        backend = attempt.backend
        backend.files[attempt.staging_prefix + "/clips/clip-01.mp4"] = b"tampered"
        attempt.finish_upload()
        with self.assertRaisesRegex(SafetyError, "size/checksum mismatch"):
            attempt.verify_staging()

    def test_06_existing_final_path_blocks_promotion_without_overwrite(self):
        backend, attempt = self.ready_to_promote()
        existing = f"{attempt.final_prefix}/keep.txt"
        backend.put_new(existing, b"preserve-me")
        with self.assertRaisesRegex(SafetyError, "refusing overwrite"):
            attempt.promote()
        self.assertEqual(backend.files[existing], b"preserve-me")
        self.assertEqual(attempt.state, State.UNRESOLVED)

    def test_07_failure_before_promotion_preserves_staging(self):
        backend, attempt = self.ready_to_promote()
        before = dict(backend.under(attempt.staging_prefix))
        attempt.promote("fail_before")
        self.assertEqual(attempt.state, State.UNRESOLVED)
        self.assertEqual(backend.under(attempt.staging_prefix), before)
        self.assertFalse(backend.prefix_exists(attempt.final_prefix))

    def test_08_lost_promotion_response_is_reconciled_read_only(self):
        backend, attempt = self.ready_to_promote()
        attempt.promote("lost_response")
        self.assertEqual(attempt.state, State.UNRESOLVED)
        self.assertTrue(attempt.reconcile_final())
        self.assertEqual(attempt.state, State.FINAL_VERIFIED)

    def test_09_partial_promotion_stays_unresolved_and_preserves_both(self):
        backend, attempt = self.ready_to_promote()
        attempt.promote("partial")
        self.assertEqual(attempt.state, State.UNRESOLVED)
        self.assertTrue(backend.prefix_exists(attempt.staging_prefix))
        self.assertTrue(backend.prefix_exists(attempt.final_prefix))
        self.assertFalse(attempt.reconcile_final())
        self.assertTrue(backend.prefix_exists(attempt.staging_prefix))

    def test_10_workers_get_distinct_staging_paths(self):
        backend = MemoryBackend()
        _, first = self.make_attempt(backend, "attempt-a")
        _, second = self.make_attempt(backend, "attempt-b")
        first.begin()
        second.begin()
        first.upload("clips/clip-01.mp4", b"clip-one")
        second.upload("clips/clip-01.mp4", b"clip-one")
        self.assertNotEqual(first.staging_prefix, second.staging_prefix)
        self.assertEqual(len(backend.files), 2)

    def test_11_insufficient_capacity_blocks_before_staging_write(self):
        backend, attempt = self.make_attempt()
        required = sum(map(len, attempt.expected.values()))
        with self.assertRaisesRegex(SafetyError, "Insufficient capacity"):
            attempt.check_capacity(required - 1, reserve_bytes=1)
        self.assertEqual(backend.files, {})
        self.assertEqual(attempt.state, State.ABSENT)

    def test_attempt_refuses_reuse_of_existing_staging_prefix(self):
        backend, first = self.make_attempt()
        first.begin()
        backend.put_new(f"{first.staging_prefix}/orphan.bin", b"preserve")
        second = StagedAttempt(
            backend, "job-1", "task-1", "try-1", first.expected
        )
        with self.assertRaisesRegex(SafetyError, "never reuse"):
            second.begin()
        self.assertEqual(backend.files[f"{first.staging_prefix}/orphan.bin"], b"preserve")

    def test_12_existing_final_is_never_replaced_even_if_invalid(self):
        backend, attempt = self.ready_to_promote()
        marker = f"{attempt.final_prefix}/_SUCCESS.json"
        backend.put_new(marker, b"invalid marker")
        with self.assertRaises(SafetyError):
            attempt.promote()
        self.assertEqual(backend.files[marker], b"invalid marker")

    def test_rejects_unsafe_identifiers_and_inventory_paths(self):
        backend = MemoryBackend()
        with self.assertRaises(ValueError):
            StagedAttempt(backend, "../job", "task", "attempt", {"clip.mp4": b"x"})
        with self.assertRaises(ValueError):
            StagedAttempt(backend, "job", "task", "attempt", {"../clip.mp4": b"x"})

    def test_corrupt_staging_manifest_blocks_promotion(self):
        backend, attempt = self.ready_to_promote()
        marker = attempt.staging_prefix + "/_SUCCESS.json"
        backend.files[marker] = b"corrupted"
        with self.assertRaisesRegex(SafetyError, "manifest read-back mismatch"):
            attempt.promote()
        self.assertFalse(backend.prefix_exists(attempt.final_prefix))
        self.assertEqual(attempt.state, State.UNRESOLVED)

    def test_unexpected_staging_entry_blocks_verification(self):
        backend, attempt = self.make_attempt()
        attempt.begin()
        for path, data in attempt.expected.items():
            attempt.upload(path, data)
        backend.put_new(attempt.staging_prefix + "/extra.tmp", b"unexpected")
        attempt.finish_upload()
        with self.assertRaisesRegex(SafetyError, "inventory mismatch"):
            attempt.verify_staging()

    def test_store_never_overwrites_an_object(self):
        backend = MemoryBackend()
        backend.put_new("safe/file", b"original")
        with self.assertRaises(SafetyError):
            backend.put_new("safe/file", b"replacement")
        self.assertEqual(backend.files["safe/file"], b"original")


if __name__ == "__main__":
    unittest.main()
