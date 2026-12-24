import unittest

from scripts.autoclip_adapter import AdapterContext, AdapterError, ReadOnlyAutoClipAdapter


INPUT_ID = "input-folder"
OUTPUT_ID = "output-folder"


class FakeDrive:
    def __init__(self, items, next_page=False):
        self.items = items
        self.next_page = next_page
        self.requested_parent = None
        self.requested_page_size = None

    def list_direct_children(self, parent_id, *, page_size):
        self.requested_parent = parent_id
        self.requested_page_size = page_size
        return {"items": self.items, "next_page": self.next_page}


class FakeJobs:
    def __init__(self):
        self.tasks = {
            "job-queued": {"status": "queued", "created_at": "2026-12-24T00:00:00Z"},
            "job-running": {"status": "running", "stage": "harp", "updated_at": "2026-12-24T00:01:00Z"},
            "job-done": {"status": "succeeded"},
            "job-failed": {"status": "failed", "safe_error": "ffmpeg exited"},
        }
        self.owned = {("user-a", job_id) for job_id in self.tasks}
        self.artifacts = []
        self.reports = {}
        self.lookups = []

    def get_task_by_job_id(self, job_id):
        self.lookups.append(job_id)
        return self.tasks.get(job_id)

    def user_can_access_job(self, user_id, job_id):
        return (user_id, job_id) in self.owned

    def list_job_artifacts(self, job_id):
        return self.artifacts

    def get_job_report(self, job_id):
        return self.reports.get(job_id)


def video(file_id="file-1", name="source.mp4", parent=INPUT_ID, **extra):
    item = {
        "id": file_id,
        "name": name,
        "mime_type": "video/mp4",
        "size_bytes": 1234,
        "modified_time": "2026-12-24T00:00:00Z",
        "parent_ids": [parent],
    }
    item.update(extra)
    return item


class ReadOnlyAdapterTests(unittest.TestCase):
    def setUp(self):
        self.drive = FakeDrive([video()])
        self.jobs = FakeJobs()
        self.adapter = ReadOnlyAutoClipAdapter(
            input_folder_id=INPUT_ID,
            output_folder_id=OUTPUT_ID,
            drive=self.drive,
            jobs=self.jobs,
        )
        self.context = AdapterContext(user_id="user-a")

    def test_input_listing_is_pinned_and_metadata_only(self):
        result = self.adapter.list_drive_inputs(self.context)
        self.assertEqual(self.drive.requested_parent, INPUT_ID)
        self.assertEqual(self.drive.requested_page_size, 100)
        self.assertEqual(result["eligible_count"], 1)
        self.assertEqual(result["items"][0]["source_id"], "file-1")
        self.assertNotIn("parent_ids", result["items"][0])
        self.assertNotIn("download_url", result["items"][0])

    def test_excludes_outside_root_folder_shortcut_and_non_video(self):
        self.drive.items = [
            video(),
            video("outside", parent="other-folder"),
            video("folder", is_folder=True),
            video("shortcut", is_shortcut=True),
            video("wrong-ext", name="notes.txt"),
            video("wrong-mime", mime_type="application/octet-stream"),
        ]
        result = self.adapter.list_drive_inputs(self.context)
        self.assertEqual([x["source_id"] for x in result["items"]], ["file-1"])

    def test_marks_truncated_page(self):
        self.drive.next_page = True
        result = self.adapter.list_drive_inputs(self.context)
        self.assertTrue(result["truncated"])

    def test_rejects_missing_authenticated_identity(self):
        with self.assertRaises(AdapterError) as caught:
            self.adapter.list_drive_inputs(AdapterContext(user_id=""))
        self.assertEqual(caught.exception.code, "unauthorized")
        self.assertEqual(self.drive.requested_parent, None)

    def test_status_mapping_is_truthful(self):
        self.assertEqual(self.adapter.get_job_status(self.context, "job-queued")["status"], "queued")
        self.assertEqual(self.adapter.get_job_status(self.context, "job-running")["stage"], "harp")
        self.assertEqual(self.adapter.get_job_status(self.context, "job-done")["status"], "completed")
        self.assertEqual(self.adapter.get_job_status(self.context, "job-failed")["error_summary"], "ffmpeg exited")

    def test_denies_another_users_job_without_leaking_existence(self):
        with self.assertRaises(AdapterError) as caught:
            self.adapter.get_job_status(AdapterContext(user_id="user-b"), "job-queued")
        self.assertEqual(caught.exception.status, 404)
        self.assertNotIn("job-queued", self.jobs.lookups)

    def test_rejects_invalid_job_identifier(self):
        with self.assertRaises(AdapterError) as caught:
            self.adapter.get_job_status(self.context, "../other")
        self.assertEqual(caught.exception.code, "invalid_job_id")

    def test_filters_results_to_exact_job_and_output_root(self):
        self.jobs.artifacts = [
            {"id": "a1", "name": "clip.mp4", "mime_type": "video/mp4", "size_bytes": 10,
             "parent_job_id": "job-done", "output_root_id": OUTPUT_ID, "download_url": "https://private"},
            {"id": "b1", "name": "other.mp4", "parent_job_id": "job-other", "output_root_id": OUTPUT_ID},
            {"id": "c1", "name": "wrong-root.mp4", "parent_job_id": "job-done", "output_root_id": "other-root"},
        ]
        result = self.adapter.list_job_results(self.context, "job-done")
        self.assertEqual([x["artifact_id"] for x in result["items"]], ["a1"])
        self.assertNotIn("download_url", result["items"][0])

    def test_report_not_ready_is_explicit(self):
        self.assertEqual(
            self.adapter.get_job_report(self.context, "job-done"),
            {"job_id": "job-done", "status": "not_ready"},
        )

    def test_report_is_job_bound_and_redacted(self):
        self.jobs.reports["job-done"] = {
            "job_id": "job-done",
            "harp": {"score": 91, "api_token": "do-not-return"},
            "notes": "Authorization: Bearer abcdefghijklmnop",
            "lease_token": "private",
        }
        result = self.adapter.get_job_report(self.context, "job-done")
        self.assertEqual(result["report"]["harp"]["score"], 91)
        self.assertNotIn("api_token", result["report"]["harp"])
        self.assertNotIn("lease_token", result["report"])
        self.assertIn("[REDACTED]", result["report"]["notes"])

    def test_rejects_report_for_different_job(self):
        self.jobs.reports["job-done"] = {"job_id": "job-other", "harp": {}}
        with self.assertRaises(AdapterError) as caught:
            self.adapter.get_job_report(self.context, "job-done")
        self.assertEqual(caught.exception.code, "invalid_report")


if __name__ == "__main__":
    unittest.main()
