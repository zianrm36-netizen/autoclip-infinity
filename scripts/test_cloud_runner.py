"""Unit tests for Cloud Runner payload validation."""
import unittest

from scripts.cloud_runner import validate_task_payload


class CloudRunnerPayloadTests(unittest.TestCase):
    def test_valid_payload_uses_task_id_when_job_id_missing(self):
        task = {
            "id": "task-123",
            "payload": {"video": "source video.mp4", "language": "id", "max_clips": 3},
        }
        self.assertEqual(
            validate_task_payload(task),
            ("source video.mp4", "task-123", "id", 3),
        )

    def test_rejects_path_traversal_and_urls(self):
        for value in ("../secret.mp4", "..", "folder/video.mp4", r"..\\secret.mp4", "https://example/video.mp4"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_task_payload({"id": "task-1", "payload": {"video": value}})

    def test_rejects_unknown_fields_and_invalid_clip_count(self):
        cases = [
            {"video": "a.mp4", "unexpected": True},
            {"video": "a.mp4", "max_clips": 0},
            {"video": "a.mp4", "max_clips": True},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    validate_task_payload({"id": "task-1", "payload": payload})


if __name__ == "__main__":
    unittest.main()
