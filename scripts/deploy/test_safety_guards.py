import unittest

from scripts.deploy.safety_guards import select_d1_database_id, validate_task_snapshot


class D1InventoryTests(unittest.TestCase):
    def test_single_match_returns_uuid(self):
        self.assertEqual(select_d1_database_id({"success": True, "result": [
            {"name": "other", "uuid": "other-id"},
            {"name": "autoclip-bridge-staging-db", "uuid": "staging-id"},
        ]}), "staging-id")

    def test_missing_database_is_safe_to_create(self):
        self.assertIsNone(select_d1_database_id({"success": True, "result": []}))

    def test_failed_response_rejected(self):
        with self.assertRaises(ValueError):
            select_d1_database_id({"success": False, "result": []})

    def test_non_list_result_rejected(self):
        with self.assertRaises(ValueError):
            select_d1_database_id({"success": True, "result": {}})

    def test_malformed_inventory_entry_rejected(self):
        with self.assertRaisesRegex(ValueError, "malformed database entries"):
            select_d1_database_id({"success": True, "result": [None]})

    def test_full_page_rejected(self):
        payload = {"success": True, "result": [{"name": "other"}] * 100}
        with self.assertRaisesRegex(ValueError, "page cap"):
            select_d1_database_id(payload)

    def test_duplicate_database_names_rejected(self):
        payload = {"success": True, "result": [
            {"name": "autoclip-bridge-staging-db", "uuid": "one"},
            {"name": "autoclip-bridge-staging-db", "uuid": "two"},
        ]}
        with self.assertRaisesRegex(ValueError, "Multiple"):
            select_d1_database_id(payload)

    def test_missing_uuid_rejected(self):
        payload = {"success": True, "result": [{"name": "autoclip-bridge-staging-db"}]}
        with self.assertRaisesRegex(ValueError, "UUID"):
            select_d1_database_id(payload)


class TaskSnapshotTests(unittest.TestCase):
    def test_idle_snapshot_accepted(self):
        tasks = [{"id": "done", "status": "succeeded"}]
        self.assertEqual(validate_task_snapshot({"tasks": tasks}), tasks)

    def test_missing_or_malformed_snapshot_rejected(self):
        for payload in (None, {}, {"tasks": "unknown"}, {"tasks": [None]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_task_snapshot(payload)

    def test_full_snapshot_rejected(self):
        with self.assertRaisesRegex(ValueError, "visibility cap"):
            validate_task_snapshot({"tasks": [{"status": "succeeded"}] * 100})

    def test_active_snapshot_rejected(self):
        for status in ("queued", "running"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "queued/running"):
                validate_task_snapshot({"tasks": [{"status": status}]})

    def test_missing_or_unknown_status_rejected(self):
        for task in ({}, {"status": None}, {"status": "pending"}, {"status": "cancelled"}):
            with self.subTest(task=task), self.assertRaisesRegex(ValueError, "missing or unknown status"):
                validate_task_snapshot({"tasks": [task]})


if __name__ == "__main__":
    unittest.main()
