import contextlib
import io
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from scripts import prune_output as prune


class PruneOutputTests(unittest.TestCase):
    def test_dry_run_keeps_newest_and_marks_oldest(self):
        folders = ["JOB-NEW/", "JOB-OLD/", "LEGACY/"]

        def fake_command(*args):
            if args[1] == "lsf" and args[2] == prune.REMOTE:
                return "\n".join(folders)
            return "PIPELINE/\n"

        def fake_report(path, folder):
            if folder == "LEGACY":
                raise RuntimeError("Missing metadata")
            stamp = 20 if folder == "JOB-NEW" else 10
            return (
                folder,
                "1",
                datetime.fromtimestamp(stamp, timezone.utc),
            )

        runs = {
            "JOB-NEW": ("completed", "success", "1"),
            "JOB-OLD": ("completed", "success", "1"),
        }

        output = io.StringIO()
        with patch.object(prune, "command", side_effect=fake_command) as cmd, \
             patch.object(prune, "github_runs", return_value=runs), \
             patch.object(prune, "read_report", side_effect=fake_report), \
             patch.object(prune, "KEEP", 1), \
             contextlib.redirect_stdout(output):
            prune.main()

        result = output.getvalue()
        self.assertIn("KEEP: JOB-NEW", result)
        self.assertIn("WOULD PRUNE: JOB-OLD", result)
        self.assertIn("PROTECT: LEGACY", result)
        self.assertIn("DRY-RUN ONLY", result)
        self.assertFalse(any("purge" in str(c) for c in cmd.call_args_list))

    def test_github_failure_stops_before_drive_listing(self):
        with patch.object(
            prune, "github_runs", side_effect=RuntimeError("API unavailable")
        ), patch.object(prune, "command") as cmd:
            with self.assertRaises(RuntimeError):
                prune.main()
            cmd.assert_not_called()


    def test_invalid_keep_stops_before_drive_listing(self):
        for value in ("abc", "-1"):
            with self.subTest(keep=value):
                with patch.object(prune, "KEEP", value):
                    with patch.object(prune, "github_runs", return_value={}):
                        with patch.object(prune, "command") as cmd:
                            with self.assertRaises(RuntimeError):
                                prune.main()
                            cmd.assert_not_called()



    def test_github_runs_rejects_invalid_api_responses(self):
        invalid_responses = [
            [],
            {"total_count": -1, "workflow_runs": []},
            {"total_count": 1, "workflow_runs": [
                {"id": "123", "status": "completed",
                 "conclusion": "success", "run_attempt": 1}
            ]},
            {"total_count": 1, "workflow_runs": [
                {"id": 123, "status": "completed",
                 "conclusion": "success", "run_attempt": 0}
            ]},
            {"total_count": 1, "workflow_runs": [
                {"id": 123, "status": "unknown",
                 "conclusion": "success", "run_attempt": 1}
            ]},
        ]

        for payload in invalid_responses:
            with self.subTest(payload=payload):
                response = unittest.mock.MagicMock()
                response.__enter__.return_value = response

                with patch.object(prune, "TOKEN", "fake-token"):
                    with patch.object(prune, "REPO", "owner/repo"):
                        with patch.object(
                            prune.urllib.request,
                            "urlopen",
                            return_value=response,
                        ):
                            with patch.object(
                                prune.json, "load", return_value=payload
                            ):
                                with self.assertRaises(RuntimeError):
                                    prune.github_runs()

    def test_read_report_rejects_invalid_job_ids(self):
        invalid_ids = ["JOB/OLD", "JOB OLD", ".", "..", "JOB@OLD"]

        for job_id in invalid_ids:
            with self.subTest(job_id=job_id):
                report = {
                    "job_id": job_id,
                    "status": "completed",
                    "github_run_id": "123",
                    "github_run_attempt": "1",
                    "finished_at": "2026-12-20T10:00:00+00:00",
                }
                with patch.object(
                    prune, "command", return_value=__import__("json").dumps(report)
                ):
                    with self.assertRaises(RuntimeError):
                        prune.read_report("fake/path", "JOB-OLD")

    def test_invalid_folders_are_never_processed(self):
        folders = ["../", "./", "BAD@JOB/"]

        def fake_command(*args):
            if args[1] == "lsf" and args[2] == prune.REMOTE:
                return "\n".join(folders)
            raise AssertionError(f"Invalid folder reached rclone: {args}")

        output = io.StringIO()
        with patch.object(prune, "command", side_effect=fake_command):
            with patch.object(prune, "github_runs", return_value={}):
                with patch.object(prune, "KEEP", 5):
                    with contextlib.redirect_stdout(output):
                        prune.main()

        result = output.getvalue()
        self.assertIn("invalid folder name", result)
        self.assertEqual(result.count("PROTECT:"), 3)

    def test_github_runs_reads_multiple_pages(self):
        payloads = [
            {
                "total_count": 2,
                "workflow_runs": [
                    {"id": 101, "status": "completed",
                     "conclusion": "success", "run_attempt": 1}
                ],
            },
            {
                "total_count": 2,
                "workflow_runs": [
                    {"id": 102, "status": "completed",
                     "conclusion": "success", "run_attempt": 2}
                ],
            },
        ]

        responses = []
        for _ in payloads:
            response = unittest.mock.MagicMock()
            response.__enter__.return_value = response
            responses.append(response)

        with patch.object(prune, "TOKEN", "fake-token"):
            with patch.object(prune, "REPO", "owner/repo"):
                with patch.object(
                    prune.urllib.request, "urlopen", side_effect=responses
                ) as urlopen:
                    with patch.object(
                        prune.json, "load", side_effect=payloads
                    ):
                        result = prune.github_runs()

        self.assertEqual(result["101"], ("completed", "success", "1"))
        self.assertEqual(result["102"], ("completed", "success", "2"))
        self.assertEqual(urlopen.call_count, 2)
        self.assertIn("page=1", urlopen.call_args_list[0].args[0].full_url)
        self.assertIn("page=2", urlopen.call_args_list[1].args[0].full_url)

    def test_github_runs_rejects_duplicate_and_count_mismatch(self):
        duplicate = {
            "total_count": 2,
            "workflow_runs": [
                {"id": 101, "status": "completed",
                 "conclusion": "success", "run_attempt": 1},
                {"id": 101, "status": "completed",
                 "conclusion": "success", "run_attempt": 1},
            ],
        }
        mismatch = {
            "total_count": 2,
            "workflow_runs": [
                {"id": 101, "status": "completed",
                 "conclusion": "success", "run_attempt": 1},
            ],
        }

        for payload in (duplicate, mismatch):
            with self.subTest(payload=payload):
                response = unittest.mock.MagicMock()
                response.__enter__.return_value = response

                with patch.object(prune, "TOKEN", "fake-token"):
                    with patch.object(prune, "REPO", "owner/repo"):
                        with patch.object(
                            prune.urllib.request, "urlopen",
                            return_value=response,
                        ):
                            with patch.object(
                                prune.json, "load", return_value=payload
                            ):
                                with self.assertRaises(RuntimeError):
                                    prune.github_runs()


    def test_read_report_validates_timestamp_and_run_metadata(self):
        base = {
            "job_id": "JOB-VALID",
            "status": "completed",
            "github_run_id": "123",
            "github_run_attempt": "1",
            "finished_at": "2026-12-20T10:00:00+00:00",
        }

        with patch.object(
            prune, "command", return_value=__import__("json").dumps(base)
        ):
            run_id, attempt, timestamp = prune.read_report(
                "fake/path", "JOB-VALID"
            )
        self.assertEqual(run_id, "123")
        self.assertEqual(attempt, "1")
        self.assertIsNotNone(timestamp.tzinfo)

        invalid_reports = [
            {**base, "finished_at": "not-a-timestamp"},
            {**base, "finished_at": "2026-12-20T10:00:00"},
            {**base, "github_run_id": "abc"},
            {**base, "github_run_attempt": "0"},
            {**base, "status": "in_progress"},
        ]

        for report in invalid_reports:
            with self.subTest(report=report):
                with patch.object(
                    prune, "command",
                    return_value=__import__("json").dumps(report),
                ):
                    with self.assertRaises((RuntimeError, ValueError)):
                        prune.read_report("fake/path", "JOB-VALID")

    def test_analysis_only_folder_is_eligible(self):
        output = io.StringIO()
        report_path = f"{prune.REMOTE}/JOB-ANALYSIS/ANALYSIS/pipeline_report.json"

        def fake_command(*args):
            if args[1] == "lsf" and args[2] == prune.REMOTE:
                return "JOB-ANALYSIS/"
            if args[1] == "lsf" and args[2] == f"{prune.REMOTE}/JOB-ANALYSIS":
                return "ANALYSIS/"
            raise AssertionError(f"Unexpected command: {args}")

        with patch.object(prune, "command", side_effect=fake_command), \
             patch.object(prune, "github_runs", return_value={"101": ("completed", "success", "1")}), \
             patch.object(prune, "read_report", return_value=("101", "1", datetime(2026, 12, 20, tzinfo=timezone.utc))) as read_report, \
             patch.object(prune, "KEEP", 1), \
             contextlib.redirect_stdout(output):
            prune.main()

        self.assertIn("KEEP: JOB-ANALYSIS", output.getvalue())
        read_report.assert_called_once_with(report_path, "JOB-ANALYSIS")

    def test_both_modes_must_have_valid_reports(self):
        output = io.StringIO()
        report_paths = [
            f"{prune.REMOTE}/JOB-BOTH/ANALYSIS/pipeline_report.json",
            f"{prune.REMOTE}/JOB-BOTH/PIPELINE/pipeline_report.json",
        ]

        def fake_command(*args):
            if args[1] == "lsf" and args[2] == prune.REMOTE:
                return "JOB-BOTH/"
            if args[1] == "lsf" and args[2] == f"{prune.REMOTE}/JOB-BOTH":
                return "ANALYSIS/\nPIPELINE/"
            raise AssertionError(f"Unexpected command: {args}")

        def fake_report(path, folder):
            run_id = "101" if "/ANALYSIS/" in path else "102"
            stamp = 10 if run_id == "101" else 20
            return (run_id, "1", datetime.fromtimestamp(stamp, timezone.utc))

        runs = {
            "101": ("completed", "success", "1"),
            "102": ("completed", "success", "1"),
        }
        with patch.object(prune, "command", side_effect=fake_command), \
             patch.object(prune, "github_runs", return_value=runs), \
             patch.object(prune, "read_report", side_effect=fake_report) as read_report, \
             patch.object(prune, "KEEP", 1), \
             contextlib.redirect_stdout(output):
            prune.main()

        self.assertIn("KEEP: JOB-BOTH", output.getvalue())
        self.assertEqual([c.args[0] for c in read_report.call_args_list], report_paths)

    def test_one_invalid_mode_protects_entire_folder(self):
        output = io.StringIO()

        def fake_command(*args):
            if args[1] == "lsf" and args[2] == prune.REMOTE:
                return "JOB-BOTH/"
            if args[1] == "lsf" and args[2] == f"{prune.REMOTE}/JOB-BOTH":
                return "ANALYSIS/\nPIPELINE/"
            raise AssertionError(f"Unexpected command: {args}")

        def fake_report(path, folder):
            if "/PIPELINE/" in path:
                raise RuntimeError("Invalid PIPELINE report")
            return ("101", "1", datetime(2026, 12, 20, tzinfo=timezone.utc))

        runs = {"101": ("completed", "success", "1")}
        with patch.object(prune, "command", side_effect=fake_command) as cmd, \
             patch.object(prune, "github_runs", return_value=runs), \
             patch.object(prune, "read_report", side_effect=fake_report), \
             patch.object(prune, "KEEP", 1), \
             contextlib.redirect_stdout(output):
            prune.main()

        result = output.getvalue()
        self.assertIn("PROTECT: JOB-BOTH", result)
        self.assertNotIn("KEEP: JOB-BOTH", result)
        self.assertNotIn("WOULD PRUNE: JOB-BOTH", result)
        self.assertFalse(any("purge" in str(c) for c in cmd.call_args_list))

if __name__ == "__main__":
    unittest.main()
