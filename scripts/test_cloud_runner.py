"""Unit tests for Cloud Runner payload validation and optional integrations."""
import builtins
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.cloud_runner import (
    build_router,
    Heartbeat,
    LeaseLost,
    run_command,
    stage_timeout,
    ensure_drive_space,
    require_successful_pipeline,
    validate_task_payload,
    verify_drive_upload,
    verify_local_clips,
    probe_source_media,
    set_active_stage,
    write_supervisor_failure_report,
)



class RetryableFailureClassificationTests(unittest.TestCase):
    def test_network_timeout_and_transient_process_errors_are_retryable(self):
        import subprocess
        import urllib.error
        from scripts.cloud_runner import is_retryable_failure

        self.assertTrue(is_retryable_failure(TimeoutError("network timeout")))
        self.assertTrue(is_retryable_failure(ConnectionError("connection reset")))
        self.assertTrue(is_retryable_failure(urllib.error.URLError("temporary DNS failure")))
        self.assertFalse(is_retryable_failure(urllib.error.URLError("certificate verify failed")))
        self.assertFalse(is_retryable_failure(urllib.error.URLError("unknown url type: ftp")))
        import ssl
        self.assertFalse(is_retryable_failure(urllib.error.URLError(
            ssl.SSLCertVerificationError(1, "certificate verify failed")
        )))
        self.assertFalse(is_retryable_failure(urllib.error.URLError(
            ssl.SSLError(1, "certificate verify failed")
        )))
        import socket
        self.assertTrue(is_retryable_failure(urllib.error.URLError(
            socket.gaierror(socket.EAI_AGAIN, "temporary failure in name resolution")
        )))
        self.assertFalse(is_retryable_failure(urllib.error.URLError(
            socket.gaierror(socket.EAI_NONAME, "name or service not known")
        )))
        self.assertTrue(is_retryable_failure(urllib.error.URLError(
            ConnectionResetError("connection reset")
        )))
        self.assertTrue(is_retryable_failure(subprocess.TimeoutExpired(["ffmpeg"], 10)))
        transient = subprocess.CalledProcessError(
            1, ["rclone"], stderr="Failed to connect: connection reset"
        )
        self.assertTrue(is_retryable_failure(transient))
        self.assertTrue(is_retryable_failure(subprocess.CalledProcessError(
            1, ["rclone"], stderr="temporary failure in name resolution"
        )))
        for permanent_detail in (
            "lookup storage.example: no such host",
            "lookup storage.example: name or service not known",
            "tls: failed to verify certificate: x509: certificate signed by unknown authority",
        ):
            self.assertFalse(is_retryable_failure(subprocess.CalledProcessError(
                1, ["rclone"], stderr=permanent_detail
            )))
        rclone_failure = subprocess.CalledProcessError(1, ["rclone", "copy"])
        self.assertFalse(is_retryable_failure(rclone_failure))
        self.assertFalse(is_retryable_failure(subprocess.CalledProcessError(
            1, ["rclone", "copy"], stderr="Failed to copy: quota exceeded"
        )))
        self.assertFalse(is_retryable_failure(subprocess.CalledProcessError(
            1, ["rclone", "copy"], stderr="401 Unauthorized"
        )))

    def test_lease_aware_command_captures_stderr_for_classification(self):
        import sys
        from scripts.cloud_runner import run_command_with_heartbeat, is_retryable_failure

        class HealthyHeartbeat:
            def check(self):
                return None

        with self.assertRaises(subprocess.CalledProcessError) as raised:
            run_command_with_heartbeat(
                [sys.executable, "-c", "import sys; print('quota exceeded', file=sys.stderr); sys.exit(3)"],
                HealthyHeartbeat(),
                timeout=5,
            )
        self.assertIn("quota exceeded", raised.exception.stderr)
        self.assertFalse(is_retryable_failure(raised.exception))

    def test_local_resource_and_permission_errors_are_not_retryable(self):
        import errno
        from scripts.cloud_runner import is_retryable_failure

        self.assertFalse(is_retryable_failure(OSError(errno.ENOSPC, "disk full")))
        self.assertFalse(is_retryable_failure(PermissionError(errno.EACCES, "permission denied")))
        self.assertTrue(is_retryable_failure(OSError(errno.ECONNRESET, "connection reset")))

    def test_permanent_input_and_unknown_errors_are_not_retryable(self):
        from scripts.cloud_runner import is_retryable_failure

        self.assertFalse(is_retryable_failure(ValueError("invalid clip settings")))
        self.assertFalse(is_retryable_failure(FileNotFoundError("missing ffmpeg")))
        self.assertFalse(is_retryable_failure(RuntimeError("corrupt media output")))



class SuccessReportRecoveryTests(unittest.TestCase):
    def test_reconciles_lost_success_response_from_bridge_status(self):
        from scripts.cloud_runner import report_success_with_retry

        def api_side_effect(method, path, body=None):
            if method == "POST":
                raise TimeoutError("response lost after request")
            if method == "GET":
                return {"task": {"status": "succeeded"}}
            raise AssertionError(f"unexpected API call: {method} {path}")

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            self.assertTrue(report_success_with_retry(
                "task-1", "lease-token", {"job_id": "job-1"}
            ))

    def test_retries_success_report_when_bridge_still_shows_running(self):
        from scripts.cloud_runner import report_success_with_retry

        calls = []
        def api_side_effect(method, path, body=None):
            calls.append((method, path))
            if method == "POST" and calls.count(("POST", path)) == 1:
                raise TimeoutError("temporary network failure")
            if method == "GET":
                return {"task": {"status": "running"}}
            if method == "POST":
                return {"ok": True, "task": {"status": "succeeded"}}
            raise AssertionError(f"unexpected API call: {method} {path}")

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            with patch("scripts.cloud_runner.time.sleep"):
                self.assertTrue(report_success_with_retry(
                    "task-1", "lease-token", {"job_id": "job-1"}
                ))

        self.assertEqual(sum(1 for method, _ in calls if method == "POST"), 2)

    def test_returns_uncertain_after_all_success_reports_fail(self):
        from scripts.cloud_runner import report_success_with_retry

        def api_side_effect(method, path, body=None):
            if method == "POST":
                raise TimeoutError("network unavailable")
            return {"task": {"status": "running"}}

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            with patch("scripts.cloud_runner.time.sleep"):
                self.assertFalse(report_success_with_retry(
                    "task-1", "lease-token", {"job_id": "job-1"}, retries=2
                ))


class FailureReportRecoveryTests(unittest.TestCase):
    def test_reconciles_lost_failure_response_from_bridge_status(self):
        from scripts.cloud_runner import report_failure_with_retry

        def api_side_effect(method, path, body=None):
            if method == "POST":
                raise TimeoutError("response lost after request")
            if method == "GET":
                return {"task": {"status": "failed"}}
            raise AssertionError(f"unexpected API call: {method} {path}")

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            self.assertTrue(report_failure_with_retry(
                "task-1", "lease-token", "RuntimeError: simulated failure"
            ))

    def test_retries_failure_report_when_bridge_still_shows_running(self):
        from scripts.cloud_runner import report_failure_with_retry

        calls = []
        def api_side_effect(method, path, body=None):
            calls.append((method, path))
            if method == "POST" and calls.count(("POST", path)) == 1:
                raise TimeoutError("temporary network failure")
            if method == "GET":
                return {"task": {"status": "running"}}
            if method == "POST":
                self.assertEqual(body["status"], "failed")
                return {"ok": True}
            raise AssertionError(f"unexpected API call: {method} {path}")

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            with patch("scripts.cloud_runner.time.sleep"):
                self.assertTrue(report_failure_with_retry(
                    "task-1", "lease-token", "RuntimeError: simulated failure"
                ))
        self.assertEqual(sum(1 for method, _ in calls if method == "POST"), 2)

    def test_returns_uncertain_after_all_failure_reports_fail(self):
        from scripts.cloud_runner import report_failure_with_retry

        def api_side_effect(method, path, body=None):
            if method == "POST":
                raise TimeoutError("network unavailable")
            return {"task": {"status": "running"}}

        with patch("scripts.cloud_runner.api", side_effect=api_side_effect):
            with patch("scripts.cloud_runner.time.sleep"):
                self.assertFalse(report_failure_with_retry(
                    "task-1", "lease-token", "RuntimeError: simulated failure", retries=2
                ))


class HeartbeatTests(unittest.TestCase):
    def test_retries_transient_heartbeat_failure(self):
        calls = []
        recovered = threading.Event()

        def flaky_api(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("temporary network failure")
            recovered.set()
            return {}

        with patch("scripts.cloud_runner.api", side_effect=flaky_api):
            with patch("scripts.cloud_runner.HEARTBEAT_SECONDS", 0.01):
                with patch("scripts.cloud_runner.HEARTBEAT_RETRY_DELAY_SECONDS", 0):
                    heartbeat = Heartbeat("task-1", "lease-token")
                    heartbeat.start()
                    self.assertTrue(recovered.wait(1))
                    heartbeat.close()

        self.assertEqual(len(calls), 2)

    def test_does_not_retry_failed_inflight_heartbeat_during_close(self):
        import time

        request_started = threading.Event()
        release_request = threading.Event()
        calls = []

        def failing_inflight_request(*args, **kwargs):
            calls.append(1)
            request_started.set()
            release_request.wait(1)
            raise RuntimeError("connection closed during shutdown")

        with patch("scripts.cloud_runner.api", side_effect=failing_inflight_request):
            with patch("scripts.cloud_runner.HEARTBEAT_SECONDS", 0.01):
                with patch("scripts.cloud_runner.HEARTBEAT_RETRIES", 3):
                    heartbeat = Heartbeat("task-1", "lease-token")
                    heartbeat.start()
                    self.assertTrue(request_started.wait(1))
                    closer = threading.Thread(target=heartbeat.close)
                    closer.start()
                    deadline = time.monotonic() + 1
                    while not heartbeat.stop_event.is_set() and time.monotonic() < deadline:
                        time.sleep(0.001)
                    release_request.set()
                    closer.join(1)
                    self.assertFalse(closer.is_alive())

        self.assertEqual(len(calls), 1)
        self.assertFalse(heartbeat.lost_event.is_set())

    def test_marks_lease_lost_after_all_heartbeat_retries_fail(self):
        calls = []
        exhausted = threading.Event()

        def failing_api(*args, **kwargs):
            calls.append(1)
            if len(calls) == 3:
                exhausted.set()
            raise RuntimeError("network unavailable")

        with patch("scripts.cloud_runner.api", side_effect=failing_api):
            with patch("scripts.cloud_runner.HEARTBEAT_SECONDS", 0.01):
                with patch("scripts.cloud_runner.HEARTBEAT_RETRY_DELAY_SECONDS", 0):
                    heartbeat = Heartbeat("task-1", "lease-token")
                    heartbeat.start()
                    self.assertTrue(exhausted.wait(1))
                    with self.assertRaises(LeaseLost):
                        heartbeat.close()

        self.assertEqual(len(calls), 3)


class LeaseAwareCommandTests(unittest.TestCase):
    def test_run_command_uses_lease_aware_runner_when_heartbeat_is_supplied(self):
        from scripts.cloud_runner import run_command_with_heartbeat

        heartbeat = object()
        with patch("scripts.cloud_runner.run_command_with_heartbeat") as guarded:
            run_command(["ffmpeg", "-version"], timeout=12, heartbeat=heartbeat)
        guarded.assert_called_once_with(["ffmpeg", "-version"], heartbeat, 12)

    def test_terminates_active_command_when_lease_is_lost(self):
        import sys
        from scripts.cloud_runner import run_command_with_heartbeat, LeaseLost

        class LostHeartbeat:
            def __init__(self):
                self.calls = 0
            def check(self):
                self.calls += 1
                if self.calls >= 2:
                    raise LeaseLost("lease lost")

        heartbeat = LostHeartbeat()
        with self.assertRaises(LeaseLost):
            run_command_with_heartbeat(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                heartbeat,
                timeout=5,
            )

    def test_rejects_lost_lease_before_starting_command(self):
        from scripts.cloud_runner import run_command_with_heartbeat, LeaseLost

        class LostHeartbeat:
            def check(self):
                raise LeaseLost("lease lost")

        with patch("scripts.cloud_runner.subprocess.Popen") as popen:
            with self.assertRaises(LeaseLost):
                run_command_with_heartbeat(["rclone", "copy"], LostHeartbeat())
            popen.assert_not_called()


class RunnerTimeoutTests(unittest.TestCase):
    def test_capture_refuses_to_start_when_lease_is_already_lost(self):
        from scripts.cloud_runner import run_capture

        class LostHeartbeat:
            def check(self):
                raise LeaseLost("lease lost")

        with patch("scripts.cloud_runner.subprocess.Popen") as popen:
            with self.assertRaises(LeaseLost):
                run_capture(["rclone", "lsjson", "gdrive:OUTPUT"], heartbeat=LostHeartbeat())
            popen.assert_not_called()

    def test_command_timeout_is_reported_clearly(self):
        from subprocess import TimeoutExpired
        with patch("scripts.cloud_runner.subprocess.run", side_effect=TimeoutExpired("ffmpeg", 1)):
            with self.assertRaisesRegex(TimeoutError, "exceeded its 1s timeout"):
                run_command(["ffmpeg", "-version"], timeout=1)

    def test_capture_timeout_is_reported_clearly(self):
        from subprocess import TimeoutExpired
        from scripts.cloud_runner import run_capture
        with patch("scripts.cloud_runner.subprocess.run", side_effect=TimeoutExpired("rclone", 2)):
            with self.assertRaisesRegex(TimeoutError, "exceeded its 2s timeout"):
                run_capture(["rclone", "lsjson", "gdrive:OUTPUT"], timeout=2)

    def test_stage_timeout_rejects_non_positive_values(self):
        with self.assertRaisesRegex(ValueError, "must be positive"):
            with stage_timeout("test", 0):
                pass

    def test_stage_timeout_raises_when_deadline_expires(self):
        import time
        with self.assertRaisesRegex(TimeoutError, "test stage exceeded"):
            with stage_timeout("test stage", 1):
                time.sleep(1.2)

    def test_stage_timeout_interrupts_when_lease_is_lost(self):
        import time

        class LostHeartbeat:
            def __init__(self):
                self.calls = 0
            def check(self):
                self.calls += 1
                if self.calls >= 2:
                    raise LeaseLost("lease lost during CPU stage")

        with self.assertRaisesRegex(LeaseLost, "lease lost during CPU stage"):
            with stage_timeout("long CPU stage", 30, LostHeartbeat()):
                time.sleep(5)


class DriveCapacityGuardTests(unittest.TestCase):
    def test_allows_upload_only_when_upload_and_reserve_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "clip.mp4").write_bytes(b"x" * 100)
            with patch("scripts.cloud_runner.run_capture") as run:
                run.return_value.stdout = json.dumps({"free": 150})
                self.assertEqual(ensure_drive_space(path, min_free_bytes=50), (150, 100))

    def test_blocks_upload_when_reserve_would_be_breached(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "clip.mp4").write_bytes(b"x" * 100)
            with patch("scripts.cloud_runner.run_capture") as run:
                run.return_value.stdout = json.dumps({"free": 149})
                with self.assertRaisesRegex(RuntimeError, "Insufficient Google Drive space"):
                    ensure_drive_space(path, min_free_bytes=50)

    def test_fails_closed_when_drive_free_space_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("scripts.cloud_runner.run_capture") as run:
                run.return_value.stdout = json.dumps({})
                with self.assertRaisesRegex(RuntimeError, "free-space value unavailable"):
                    ensure_drive_space(Path(tmp), min_free_bytes=0)

    def test_rejects_negative_environment_reserve_before_drive_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"DRIVE_MIN_FREE_BYTES": "-1"}):
                with patch("scripts.cloud_runner.run_capture") as run:
                    with self.assertRaisesRegex(ValueError, "non-negative integer"):
                        ensure_drive_space(Path(tmp))
                    run.assert_not_called()


class SuccessManifestReconciliationTests(unittest.TestCase):
    def _manifest(self):
        return {
            "schema_version": 1,
            "task_id": "task-1",
            "job_id": "job-1",
            "source_sha256": "a" * 64,
            "pipeline_status": "completed",
            "counts": {"clips_rendered": 1},
            "ai_verified": True,
            "files": [{"path": "clips/clip.mp4", "size": 4, "sha256": "b" * 64}],
        }

    def _run_result(self, value):
        return type("Result", (), {"stdout": value, "stderr": ""})()

    def test_reconciles_matching_manifest_inventory_and_remote_hashes_read_only(self):
        from scripts.cloud_runner import reconcile_existing_output

        manifest = self._manifest()
        with patch("scripts.cloud_runner.subprocess.run") as run, \
             patch("scripts.cloud_runner.sha256_remote_file", return_value="b" * 64):
            run.side_effect = [
                self._run_result(json.dumps(manifest)),
                self._run_result(json.dumps([{"Path": "clips/clip.mp4", "Size": 4}])),
            ]
            result = reconcile_existing_output(
                "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
            )
        self.assertTrue(result["reconciled_existing_output"])
        self.assertEqual(result["verified_drive_clips"], ["clip.mp4"])
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(call.args[0][1] in ("cat", "lsjson") for call in run.call_args_list))

    def test_rejects_manifest_for_different_task_or_source(self):
        from scripts.cloud_runner import reconcile_existing_output

        for task_id, source_hash in (("other-task", "a" * 64), ("task-1", "c" * 64)):
            with self.subTest(task_id=task_id, source_hash=source_hash):
                manifest = self._manifest()
                with patch("scripts.cloud_runner.subprocess.run") as run:
                    run.return_value = self._run_result(json.dumps(manifest))
                    with self.assertRaisesRegex(RuntimeError, "identity mismatch"):
                        reconcile_existing_output(
                            task_id, "job-1", source_hash, "gdrive:OUTPUT/job-1/PIPELINE",
                        )
                    run.assert_called_once()

    def test_rejects_malformed_or_non_object_manifest(self):
        from scripts.cloud_runner import reconcile_existing_output

        for raw in ("{partial", "[]"):
            with self.subTest(raw=raw):
                with patch("scripts.cloud_runner.subprocess.run") as run:
                    run.return_value = self._run_result(raw)
                    with self.assertRaises(RuntimeError):
                        reconcile_existing_output(
                            "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                        )

    def test_unreadable_manifest_fails_closed_with_manual_reconciliation_guidance(self):
        from scripts.cloud_runner import reconcile_existing_output

        with patch("scripts.cloud_runner.subprocess.run") as run:
            run.side_effect = subprocess.CalledProcessError(
                1, ["rclone", "cat"], stderr="object not found",
            )
            with self.assertRaisesRegex(
                RuntimeError, "no readable success manifest.*manual reconciliation",
            ):
                reconcile_existing_output(
                    "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                )
            run.assert_called_once()

    def test_rejects_missing_or_extra_remote_files(self):
        from scripts.cloud_runner import reconcile_existing_output

        manifest = self._manifest()
        for inventory in (
            [],
            [{"Path": "clips/clip.mp4", "Size": 4}, {"Path": "unexpected.txt", "Size": 1}],
            [{"Path": "clips/clip.mp4", "Size": 5}],
        ):
            with self.subTest(inventory=inventory):
                with patch("scripts.cloud_runner.subprocess.run") as run:
                    run.side_effect = [
                        self._run_result(json.dumps(manifest)),
                        self._run_result(json.dumps(inventory)),
                    ]
                    with self.assertRaisesRegex(RuntimeError, "inventory differs"):
                        reconcile_existing_output(
                            "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                        )

    def test_rejects_remote_checksum_mismatch(self):
        from scripts.cloud_runner import reconcile_existing_output

        manifest = self._manifest()
        with patch("scripts.cloud_runner.subprocess.run") as run, \
             patch("scripts.cloud_runner.sha256_remote_file", return_value="c" * 64):
            run.side_effect = [
                self._run_result(json.dumps(manifest)),
                self._run_result(json.dumps([{"Path": "clips/clip.mp4", "Size": 4}])),
            ]
            with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                reconcile_existing_output(
                    "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                )

    def test_rejects_unsafe_manifest_paths(self):
        from scripts.cloud_runner import reconcile_existing_output

        manifest = self._manifest()
        manifest["files"][0]["path"] = "../outside.mp4"
        with patch("scripts.cloud_runner.subprocess.run") as run:
            run.return_value = self._run_result(json.dumps(manifest))
            with self.assertRaisesRegex(RuntimeError, "Unsafe"):
                reconcile_existing_output(
                    "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                )


    def test_rejects_malformed_and_unsafe_remote_inventory(self):
        from scripts.cloud_runner import reconcile_existing_output

        manifest = self._manifest()
        cases = [
            ({"not": "a list"}, "not a list"),
            ([None], "Malformed"),
            ([{"Path": "../escape.mp4", "Size": 4}], "Invalid or unsafe"),
            ([{"Path": "clips/clip.mp4", "Size": True}], "Invalid or unsafe"),
            ([
                {"Path": "clips/clip.mp4", "Size": 4},
                {"Path": "clips/clip.mp4", "Size": 4},
            ], "duplicate"),
        ]
        for inventory, expected_error in cases:
            with self.subTest(inventory=inventory):
                with patch("scripts.cloud_runner.subprocess.run") as run:
                    run.side_effect = [
                        self._run_result(json.dumps(manifest)),
                        self._run_result(json.dumps(inventory)),
                    ]
                    with self.assertRaisesRegex(RuntimeError, expected_error):
                        reconcile_existing_output(
                            "task-1", "job-1", "a" * 64, "gdrive:OUTPUT/job-1/PIPELINE",
                        )


class DriveUploadVerificationTests(unittest.TestCase):
    @staticmethod
    def _result(stdout=""):
        return type("Result", (), {"stdout": stdout, "stderr": ""})()

    def test_verifies_remote_files_exact_inventory_and_expected_mp4_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips_dir = Path(tmp) / "clips"
            clips_dir.mkdir()
            for name in ("clip_01.mp4", "clip_02.mp4", "clip_03.mp4"):
                (clips_dir / name).write_bytes(b"video")
            inventory = [
                {"Path": f"clips/{name}", "Size": 5}
                for name in ("clip_01.mp4", "clip_02.mp4", "clip_03.mp4")
            ]
            with patch("scripts.cloud_runner.run_capture") as run:
                run.side_effect = [
                    self._result(),
                    self._result(json.dumps(inventory)),
                ]
                clips = verify_drive_upload(Path(tmp), "gdrive:OUTPUT/job", 3)
        self.assertEqual(clips, ["clip_01.mp4", "clip_02.mp4", "clip_03.mp4"])
        check_args = run.call_args_list[0].args[0]
        self.assertEqual(check_args[:3], ["rclone", "check", tmp])
        self.assertIn("--one-way", check_args)
        self.assertIn("--download", check_args)
        self.assertNotIn("--size-only", check_args)
        self.assertEqual(run.call_args_list[1].args[0][:3], [
            "rclone", "lsjson", "gdrive:OUTPUT/job"
        ])

    def test_accepts_successful_pipeline_output_with_zero_clips(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("scripts.cloud_runner.run_capture") as run:
                run.side_effect = [self._result(), self._result("[]")]
                clips = verify_drive_upload(Path(tmp), "gdrive:OUTPUT/job", 0)
        self.assertEqual(clips, [])
        self.assertEqual(run.call_count, 2)

    def test_fails_when_remote_clip_count_does_not_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips_dir = Path(tmp) / "clips"
            clips_dir.mkdir()
            (clips_dir / "clip_01.mp4").write_bytes(b"video")
            inventory = [{"Path": "clips/clip_01.mp4", "Size": 5}]
            with patch("scripts.cloud_runner.run_capture") as run:
                run.side_effect = [self._result(), self._result(json.dumps(inventory))]
                with self.assertRaisesRegex(RuntimeError, "expected 3"):
                    verify_drive_upload(Path(tmp), "gdrive:OUTPUT/job", 3)

    def test_rejects_unexpected_remote_files_before_success_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips_dir = Path(tmp) / "clips"
            clips_dir.mkdir()
            (clips_dir / "clip_01.mp4").write_bytes(b"video")
            inventory = [
                {"Path": "clips/clip_01.mp4", "Size": 5},
                {"Path": "unexpected.bin", "Size": 7},
            ]
            with patch("scripts.cloud_runner.run_capture") as run:
                run.side_effect = [self._result(), self._result(json.dumps(inventory))]
                with self.assertRaisesRegex(RuntimeError, "inventory differs"):
                    verify_drive_upload(Path(tmp), "gdrive:OUTPUT/job", 1)

    def test_rejects_duplicate_or_unsafe_remote_inventory_paths(self):
        cases = [
            ([{"Path": "../escape", "Size": 1}], "Unsafe or invalid"),
            ([{"Path": "duplicate", "Size": 1}, {"Path": "duplicate", "Size": 1}], "Duplicate path"),
        ]
        for inventory, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                with patch("scripts.cloud_runner.run_capture") as run:
                    run.side_effect = [self._result(), self._result(json.dumps(inventory))]
                    with self.assertRaisesRegex(RuntimeError, message):
                        verify_drive_upload(Path(tmp), "gdrive:OUTPUT/job", 0)


class RemoteOutputCollisionTests(unittest.TestCase):
    def test_detects_existing_drive_output_job_id(self):
        from scripts.cloud_runner import remote_output_exists
        with patch("scripts.cloud_runner.subprocess.run") as run:
            run.side_effect = [
                type("Result", (), {"stdout": "INPUT/\nOUTPUT/\n"})(),
                type("Result", (), {"stdout": "existing-job/\nother-job/\n"})(),
            ]
            self.assertTrue(remote_output_exists("existing-job"))
            self.assertEqual(run.call_count, 2)

    def test_allows_new_drive_output_job_id(self):
        from scripts.cloud_runner import remote_output_exists
        with patch("scripts.cloud_runner.subprocess.run") as run:
            run.side_effect = [
                type("Result", (), {"stdout": "INPUT/\nOUTPUT/\n"})(),
                type("Result", (), {"stdout": "existing-job/\n"})(),
            ]
            self.assertFalse(remote_output_exists("new-job"))
            self.assertEqual(run.call_count, 2)

    def test_missing_output_directory_is_a_clean_empty_state(self):
        from scripts.cloud_runner import remote_output_exists
        with patch("scripts.cloud_runner.subprocess.run") as run:
            run.return_value.stdout = "INPUT/\nPROCESSING/\n"
            self.assertFalse(remote_output_exists("new-job"))
            run.assert_called_once()


class LocalClipQualityTests(unittest.TestCase):
    def _valid_probe(self, duration="2.5", streams=None):
        return json.dumps({
            "format": {"duration": duration},
            "streams": streams if streams is not None else [
                {"codec_type": "video", "width": 720, "height": 1280},
                {"codec_type": "audio", "sample_rate": "44100", "channels": 2},
            ],
        })

    def test_accepts_valid_video_clip_and_checks_ffprobe(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "clip.mp4").write_bytes(b"not-empty")
            heartbeat = object()
            with patch("scripts.cloud_runner.run_capture") as capture:
                capture.return_value.stdout = self._valid_probe()
                result = verify_local_clips(Path(tmp), 1, heartbeat)
            self.assertEqual(result, ["clip.mp4"])
            self.assertEqual(capture.call_args_list[0].kwargs["heartbeat"], heartbeat)
            self.assertEqual(capture.call_args_list[0].args[0][0], "ffprobe")
            self.assertEqual(capture.call_args_list[1].args[0][0], "ffmpeg")

    def test_rejects_missing_or_extra_mp4_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "expected 1"):
                verify_local_clips(Path(tmp), 1)
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "one.mp4").write_bytes(b"x")
            with self.assertRaisesRegex(RuntimeError, "expected 0"):
                verify_local_clips(Path(tmp), 0)

    def test_rejects_empty_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "empty.mp4").write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "empty or missing"):
                verify_local_clips(Path(tmp), 1)

    def test_rejects_invalid_probe_metadata(self):
        cases = [
            ("{invalid", "could not parse"),
            (self._valid_probe(streams=[{"codec_type": "audio"}]), "no video stream"),
            (self._valid_probe(streams=[{"codec_type": "video", "width": 720, "height": 1280}]), "no audio stream"),
            (self._valid_probe(streams=[
                {"codec_type": "video", "width": 0, "height": 1280},
                {"codec_type": "audio", "sample_rate": "44100", "channels": 2},
            ]), "dimensions"),
            (self._valid_probe(streams=[
                {"codec_type": "video", "width": 1920, "height": 1080},
                {"codec_type": "audio", "sample_rate": "44100", "channels": 2},
            ]), "expected 720x1280"),
            (self._valid_probe(streams=[
                {"codec_type": "video", "width": 720, "height": 1280},
                {"codec_type": "audio", "sample_rate": "bad", "channels": 2},
            ]), "invalid audio metadata"),
            (self._valid_probe(streams=[
                {"codec_type": "video", "width": 720, "height": 1280},
                {"codec_type": "audio", "sample_rate": "4000", "channels": 2},
            ]), "implausible audio format"),
            (self._valid_probe(duration="0"), "duration"),
            (self._valid_probe(duration="nan"), "duration"),
        ]
        for output, expected in cases:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                clips = Path(tmp) / "clips"
                clips.mkdir()
                (clips / "clip.mp4").write_bytes(b"not-empty")
                with patch("scripts.cloud_runner.run_capture") as capture:
                    capture.return_value.stdout = output
                    with self.assertRaisesRegex(RuntimeError, expected):
                        verify_local_clips(Path(tmp), 1)

    def test_accepts_stream_durations_within_muxing_tolerance(self):
        streams = [
            {"codec_type": "video", "width": 720, "height": 1280, "duration": "2.5"},
            {"codec_type": "audio", "sample_rate": "44100", "channels": 2, "duration": "2.52"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "clip.mp4").write_bytes(b"not-empty")
            with patch("scripts.cloud_runner.run_capture") as capture:
                capture.return_value.stdout = self._valid_probe(streams=streams)
                self.assertEqual(verify_local_clips(Path(tmp), 1), ["clip.mp4"])

    def test_rejects_materially_truncated_audio_or_video_stream(self):
        cases = [
            [
                {"codec_type": "video", "width": 720, "height": 1280, "duration": "2.5"},
                {"codec_type": "audio", "sample_rate": "44100", "channels": 2, "duration": "1.2"},
            ],
            [
                {"codec_type": "video", "width": 720, "height": 1280, "duration": "0"},
                {"codec_type": "audio", "sample_rate": "44100", "channels": 2, "duration": "2.5"},
            ],
        ]
        for streams in cases:
            with self.subTest(streams=streams), tempfile.TemporaryDirectory() as tmp:
                clips = Path(tmp) / "clips"
                clips.mkdir()
                (clips / "clip.mp4").write_bytes(b"not-empty")
                with patch("scripts.cloud_runner.run_capture") as capture:
                    capture.return_value.stdout = self._valid_probe(streams=streams)
                    with self.assertRaisesRegex(RuntimeError, "duration"):
                        verify_local_clips(Path(tmp), 1)

    def test_ignores_unavailable_stream_durations(self):
        streams = [
            {"codec_type": "video", "width": 720, "height": 1280, "duration": "N/A"},
            {"codec_type": "audio", "sample_rate": "44100", "channels": 2},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "clip.mp4").write_bytes(b"not-empty")
            with patch("scripts.cloud_runner.run_capture") as capture:
                capture.return_value.stdout = self._valid_probe(streams=streams)
                self.assertEqual(verify_local_clips(Path(tmp), 1), ["clip.mp4"])

    def test_rejects_clip_when_full_decode_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips = Path(tmp) / "clips"
            clips.mkdir()
            (clips / "broken.mp4").write_bytes(b"not-empty")
            valid_probe = type("Result", (), {"stdout": self._valid_probe()})()
            with patch(
                "scripts.cloud_runner.run_capture",
                side_effect=[
                    valid_probe,
                    subprocess.CalledProcessError(1, ["ffmpeg"]),
                ],
            ) as capture:
                with self.assertRaisesRegex(RuntimeError, "could not fully decode"):
                    verify_local_clips(Path(tmp), 1)
            self.assertEqual(capture.call_count, 2)
            self.assertEqual(capture.call_args_list[1].args[0][0], "ffmpeg")
            self.assertIn("0:v:0", capture.call_args_list[1].args[0])

    def test_rejects_invalid_expected_count(self):
        for value in (-1, True, 1.5, "1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                verify_local_clips(Path("."), value)


class LocalSourceSpacePreflightTests(unittest.TestCase):
    def test_capacity_diagnostic_does_not_pollute_json_stdout(self):
        import contextlib
        import io
        from scripts.cloud_runner import ensure_local_space_for_source

        result = type("Result", (), {"stdout": json.dumps({"Size": 1234})})()
        disk = type("Disk", (), {"free": 4096})()
        stdout = io.StringIO()
        stderr = io.StringIO()

        with patch("scripts.cloud_runner.run_capture", return_value=result):
            with patch("scripts.cloud_runner.shutil.disk_usage", return_value=disk):
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    self.assertEqual(
                        ensure_local_space_for_source(
                            "gdrive:INPUT/source.mp4", min_free_bytes=1000
                        ),
                        (4096, 1234),
                    )

        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("Local capacity check:", stderr.getvalue())

    def test_creates_missing_runner_workspace_before_checking_disk(self):
        from scripts.cloud_runner import ensure_local_space_for_source

        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary) / "cloud-runner-work"
            result = type("Result", (), {"stdout": json.dumps({"Size": 1234})})()
            disk = type("Disk", (), {"free": 4096})()

            def disk_usage(path):
                self.assertEqual(path, workspace)
                self.assertTrue(workspace.is_dir())
                return disk

            with patch("scripts.cloud_runner.WORK", workspace):
                with patch("scripts.cloud_runner.run_capture", return_value=result):
                    with patch("scripts.cloud_runner.shutil.disk_usage", side_effect=disk_usage):
                        self.assertEqual(
                            ensure_local_space_for_source(
                                "gdrive:INPUT/source.mp4", min_free_bytes=1000
                            ),
                            (4096, 1234),
                        )

    def test_checks_source_size_and_disk_reserve_before_download(self):
        from scripts.cloud_runner import ensure_local_space_for_source

        result = type("Result", (), {"stdout": json.dumps({"Size": 1234})})()
        disk = type("Disk", (), {"free": 4096})()
        with patch("scripts.cloud_runner.run_capture", return_value=result) as capture:
            with patch("scripts.cloud_runner.shutil.disk_usage", return_value=disk):
                self.assertEqual(
                    ensure_local_space_for_source("gdrive:INPUT/source.mp4", min_free_bytes=1000),
                    (4096, 1234),
                )
        capture.assert_called_once_with(
            ["rclone", "lsjson", "--stat", "gdrive:INPUT/source.mp4"],
            timeout=120,
            heartbeat=None,
        )

    def test_refuses_download_when_disk_reserve_is_insufficient(self):
        from scripts.cloud_runner import ensure_local_space_for_source

        result = type("Result", (), {"stdout": json.dumps({"Size": 1234})})()
        disk = type("Disk", (), {"free": 2233})()
        with patch("scripts.cloud_runner.run_capture", return_value=result):
            with patch("scripts.cloud_runner.shutil.disk_usage", return_value=disk):
                with self.assertRaisesRegex(RuntimeError, "refusing download"):
                    ensure_local_space_for_source("gdrive:INPUT/source.mp4", min_free_bytes=1000)

    def test_fails_closed_when_remote_source_size_is_unavailable(self):
        from scripts.cloud_runner import ensure_local_space_for_source

        result = type("Result", (), {"stdout": json.dumps({"Name": "source.mp4"})})()
        with patch("scripts.cloud_runner.run_capture", return_value=result):
            with patch("scripts.cloud_runner.shutil.disk_usage") as disk:
                with self.assertRaisesRegex(RuntimeError, "size unavailable"):
                    ensure_local_space_for_source("gdrive:INPUT/source.mp4", min_free_bytes=0)
        disk.assert_not_called()


class PipelineUploadGuardTests(unittest.TestCase):
    def test_allows_only_fully_completed_state_with_rendered_clips(self):
        self.assertEqual(
            require_successful_pipeline({
                "status": "completed",
                "counts": {"clips_rendered": 1},
            }),
            "completed",
        )

    def test_allows_rendered_artifact_delivery_with_explicit_qc_warnings(self):
        self.assertEqual(
            require_successful_pipeline({
                "status": "completed_with_qc_warnings",
                "production_status": "rendered",
                "counts": {"clips_rendered": 1, "clips_failed": 0},
                "quality_control": {
                    "status": "rejected",
                    "clips": [{"status": "rejected", "filename": "clip.mp4"}],
                },
            }),
            "completed_with_qc_warnings",
        )

    def test_still_blocks_legacy_quality_rejected_and_partial_states(self):
        for status in ("quality_rejected", "completed_qc_review", "completed_partial"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(RuntimeError, "Pipeline ended with status"):
                    require_successful_pipeline({
                        "status": status,
                        "counts": {"clips_rendered": 1, "clips_failed": 0},
                    })

    def test_blocks_partial_render_even_when_some_clips_succeeded(self):
        with self.assertRaisesRegex(RuntimeError, "Pipeline ended with status"):
            require_successful_pipeline({
                "status": "completed_partial",
                "counts": {"clips_rendered": 1, "clips_failed": 1},
            })

    def test_blocks_analysis_only_and_failed_states(self):
        for status in (
            "completed_no_candidates", "completed_no_verified_candidates",
            "failed", "failed_render", "in_progress", None,
        ):
            with self.subTest(status=status):
                with self.assertRaisesRegex(RuntimeError, "Pipeline ended with status"):
                    require_successful_pipeline({
                        "status": status,
                        "counts": {"clips_rendered": 1},
                    })

    def test_blocks_missing_invalid_or_zero_rendered_clip_counts(self):
        for counts in (None, {}, {"clips_rendered": 0}, {"clips_rendered": -1},
                       {"clips_rendered": True}, {"clips_rendered": "1"}):
            with self.subTest(counts=counts):
                with self.assertRaisesRegex(RuntimeError, "no rendered clips"):
                    require_successful_pipeline({"status": "completed", "counts": counts})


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

    def test_rejects_dot_directory_job_ids(self):
        for value in (".", ".."):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "Invalid job_id"):
                    validate_task_payload({
                        "id": "task-1",
                        "payload": {"video": "source.mp4", "job_id": value},
                    })

    def test_rejects_job_ids_with_unsafe_leading_characters(self):
        for value in (".hidden", "_leading", "-leading"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "Invalid job_id"):
                    validate_task_payload({
                        "id": "task-1",
                        "payload": {"video": "source.mp4", "job_id": value},
                    })

    def test_accepts_job_ids_starting_with_alphanumeric(self):
        for value in ("A", "1", "a.b", "a_b", "a-b"):
            with self.subTest(value=value):
                result = validate_task_payload({
                    "id": "task-1",
                    "payload": {"video": "source.mp4", "job_id": value},
                })
                self.assertEqual(result[1], value)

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

    def test_missing_optional_router_falls_back_to_heuristics(self):
        real_import = builtins.__import__

        def import_without_router(name, *args, **kwargs):
            if name == "router.adapters":
                raise ModuleNotFoundError("No module named 'router'", name="router")
            return real_import(name, *args, **kwargs)

        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}):
            with patch("builtins.__import__", side_effect=import_without_router):
                self.assertIsNone(build_router())

    def test_pipeline_import_uses_actual_package_path(self):
        from scripts import cloud_runner
        from scripts.pipeline.full_pipeline import run_pipeline

        self.assertIn(str(cloud_runner.ROOT), sys.path)
        self.assertTrue(callable(run_pipeline))



class RouterIntegrationTests(unittest.TestCase):
    def test_build_router_uses_repository_provider_adapters_when_key_exists(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            router = build_router()
        self.assertEqual(set(router.adapters), {"groq"})
        self.assertIn("groq", router.states)

    def test_build_router_includes_only_configured_provider_keys(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "groq-test-key", "OPENROUTER_API_KEY": "openrouter-test-key"}, clear=True):
            router = build_router()
        self.assertEqual(list(router.adapters), ["groq", "openrouter"])
        self.assertEqual(set(router.states), {"groq", "openrouter"})


class LeaseCoverageTests(unittest.TestCase):
    def test_source_file_hash_checks_task_lease(self):
        import tempfile
        from pathlib import Path
        from scripts.cloud_runner import sha256_file

        class CountingHeartbeat:
            calls = 0
            def check(self):
                self.calls += 1

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.bin"
            source.write_bytes(b"x" * (1024 * 1024 + 1))
            heartbeat = CountingHeartbeat()
            digest = sha256_file(source, heartbeat)
            self.assertEqual(len(digest), 64)
            self.assertGreaterEqual(heartbeat.calls, 2)

    def test_final_output_race_check_uses_task_lease(self):
        from scripts.cloud_runner import remote_output_exists

        heartbeat = object()
        with patch("scripts.cloud_runner.run_capture") as capture:
            capture.return_value.stdout = "another-job/\\n"
            remote_output_exists("job-123", heartbeat)
            self.assertIs(capture.call_args.kwargs["heartbeat"], heartbeat)




class SourceMediaPreflightTests(unittest.TestCase):
    def _run_probe(self, payload):
        completed = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=0,
            stdout=json.dumps(payload), stderr="",
        )
        return patch("scripts.cloud_runner.run_capture", return_value=completed)

    def _valid_metadata(self):
        return {
            "format": {"duration": "12.5"},
            "streams": [
                {
                    "codec_type": "video", "codec_name": "h264",
                    "width": 1920, "height": 1080, "duration": "12.5",
                },
                {
                    "codec_type": "audio", "codec_name": "aac",
                    "duration": "12.5",
                },
            ],
        }

    def test_valid_source_returns_normalized_metadata(self):
        with self._run_probe(self._valid_metadata()) as probe:
            result = probe_source_media(Path("source.mp4"))
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["duration_seconds"], 12.5)
        self.assertEqual((result["width"], result["height"]), (1920, 1080))
        self.assertEqual(result["video_codec"], "h264")
        self.assertEqual(result["audio_codec"], "aac")
        self.assertEqual(probe.call_args.kwargs["timeout"], 60)

    def test_rejects_source_without_video_stream(self):
        payload = self._valid_metadata()
        payload["streams"] = [payload["streams"][1]]
        with self._run_probe(payload):
            with self.assertRaisesRegex(RuntimeError, "no video stream"):
                probe_source_media(Path("source.mp4"))

    def test_rejects_source_without_audio_for_transcription(self):
        payload = self._valid_metadata()
        payload["streams"] = [payload["streams"][0]]
        with self._run_probe(payload):
            with self.assertRaisesRegex(RuntimeError, "no audio stream"):
                probe_source_media(Path("source.mp4"))

    def test_rejects_invalid_video_dimensions(self):
        payload = self._valid_metadata()
        payload["streams"][0]["width"] = 0
        with self._run_probe(payload):
            with self.assertRaisesRegex(RuntimeError, "invalid video dimensions"):
                probe_source_media(Path("source.mp4"))

    def test_rejects_invalid_duration(self):
        payload = self._valid_metadata()
        payload["format"]["duration"] = "NaN"
        with self._run_probe(payload):
            with self.assertRaisesRegex(RuntimeError, "invalid media duration"):
                probe_source_media(Path("source.mp4"))

    def test_uses_stream_duration_when_format_duration_is_missing(self):
        payload = self._valid_metadata()
        payload["format"] = {}
        with self._run_probe(payload):
            result = probe_source_media(Path("source.mp4"))
        self.assertEqual(result["duration_seconds"], 12.5)

    def test_rejects_malformed_ffprobe_json(self):
        completed = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=0, stdout="{broken", stderr="",
        )
        with patch("scripts.cloud_runner.run_capture", return_value=completed):
            with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
                probe_source_media(Path("source.mp4"))


class SubtitleRuntimeTests(unittest.TestCase):
    def test_subtitle_runtime_rejects_missing_ffmpeg_filter(self):
        from scripts.cloud_runner import verify_subtitle_runtime

        result = type("Result", (), {"stdout": " ... scale V->V scale"})()
        with patch("scripts.cloud_runner.run_capture", return_value=result) as capture:
            with self.assertRaisesRegex(RuntimeError, "subtitles filter is unavailable"):
                verify_subtitle_runtime()
        capture.assert_called_once()

    def test_subtitle_runtime_rejects_missing_dejavu_font(self):
        from scripts.cloud_runner import verify_subtitle_runtime

        filters = type("Result", (), {"stdout": " ... subtitles V->V Render text subtitles"})()
        font = type("Result", (), {"stdout": "Liberation Sans"})()
        with patch("scripts.cloud_runner.run_capture", side_effect=[filters, font]):
            with self.assertRaisesRegex(RuntimeError, "DejaVu Sans font is unavailable"):
                verify_subtitle_runtime()

    def test_subtitle_runtime_accepts_filter_and_font(self):
        from scripts.cloud_runner import verify_subtitle_runtime

        filters = type("Result", (), {"stdout": " ... subtitles V->V Render text subtitles"})()
        font = type("Result", (), {"stdout": "DejaVu Sans"})()
        with patch("scripts.cloud_runner.run_capture", side_effect=[filters, font]) as capture:
            result = verify_subtitle_runtime()
        self.assertEqual(result["subtitle_filter"], "available")
        self.assertEqual(result["font_family"], "DejaVu Sans")
        self.assertEqual(capture.call_count, 2)


class PrepareRuntimeOptimizationTests(unittest.TestCase):
    def test_skips_package_managers_when_cloud_runtime_is_ready(self):
        from scripts.cloud_runner import prepare_runtime

        with patch("scripts.cloud_runner.shutil.which", return_value="/usr/bin/tool"):
            with patch("scripts.cloud_runner.importlib.util.find_spec", return_value=object()):
                with patch("scripts.cloud_runner.verify_subtitle_runtime", return_value={"subtitle_filter": "available"}):
                    with patch("scripts.cloud_runner.run_command") as command:
                        prepare_runtime(Heartbeat("test-task", "test-token"))
        command.assert_not_called()

    def test_installs_only_missing_command_dependencies(self):
        from scripts.cloud_runner import prepare_runtime

        def which(command):
            return None if command == "ffprobe" else f"/usr/bin/{command}"

        with patch("scripts.cloud_runner.shutil.which", side_effect=which):
            with patch("scripts.cloud_runner.importlib.util.find_spec", return_value=object()):
                with patch("scripts.cloud_runner.verify_subtitle_runtime", return_value={"subtitle_filter": "available"}):
                    with patch("scripts.cloud_runner.run_command") as command:
                        prepare_runtime(Heartbeat("test-task", "test-token"))
        calls = [call.args[0] for call in command.call_args_list]
        self.assertEqual(calls[0], ["sudo", "apt-get", "update"])
        self.assertEqual(
            calls[1],
            ["sudo", "apt-get", "install", "-y", "ffmpeg", "fonts-dejavu-core"],
        )
        self.assertEqual(len(calls), 2)


class ExpectedTaskIdTests(unittest.TestCase):
    def test_absent_expected_task_id_keeps_fifo_queue_mode(self):
        from scripts.cloud_runner import expected_task_id_from_env
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(expected_task_id_from_env())

    def test_valid_expected_task_id_is_returned(self):
        from scripts.cloud_runner import expected_task_id_from_env
        task_id = "12345678-1234-4abc-8def-1234567890ab"
        with patch.dict(os.environ, {"CLOUD_AGENT_TASK_ID": task_id}):
            self.assertEqual(expected_task_id_from_env(), task_id)

    def test_invalid_expected_task_id_fails_before_poll(self):
        from scripts.cloud_runner import expected_task_id_from_env
        with patch.dict(os.environ, {"CLOUD_AGENT_TASK_ID": "../other-task"}):
            with self.assertRaisesRegex(ValueError, "must be a Bridge UUID"):
                expected_task_id_from_env()


class FullPipelineOutputGuardTests(unittest.TestCase):
    def test_workflow_checks_existing_output_with_exact_line_matching(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "cloud-full-pipeline.yml"
        )
        lines = workflow.read_text(encoding="utf-8").splitlines()
        guards = [
            line.strip() for line in lines
            if 'grep -Fx -- "$JOB_ID/"' in line
        ]
        self.assertEqual(len(guards), 2)
        self.assertTrue(all('<<< "$OUTPUT_DIRS"' in line for line in guards))
        self.assertFalse(any("printf" in line for line in guards))
        self.assertIn("group: autoclip-full-pipeline", workflow.read_text(encoding="utf-8"))
        self.assertIn("cancel-in-progress: false", workflow.read_text(encoding="utf-8"))

    def test_exact_output_directory_match_does_not_match_prefix(self):
        script = (
            "OUTPUT_DIRS='PIPELINE-001/'; "
            'grep -Fx -- "$JOB_ID/" <<< "$OUTPUT_DIRS" >/dev/null'
        )
        exact = subprocess.run(
            ["bash", "-c", script],
            env={**os.environ, "JOB_ID": "PIPELINE-001"},
            check=False,
        )
        prefix = subprocess.run(
            ["bash", "-c", script],
            env={**os.environ, "JOB_ID": "PIPELINE-00"},
            check=False,
        )
        self.assertEqual(exact.returncode, 0)
        self.assertNotEqual(prefix.returncode, 0)


class CloudRunnerWorkflowContractTests(unittest.TestCase):
    def test_drive_config_is_required_before_any_queue_claim(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "cloud-agent-runner.yml"
        ).read_text(encoding="utf-8")
        install = workflow.index("name: Install rclone for cloud Drive preflight")
        configure = workflow.index("name: Configure Google Drive for the cloud worker")
        claim = workflow.index("name: Run one Bridge process task if explicitly enabled")
        self.assertLess(install, configure)
        self.assertLess(configure, claim)
        install_block = workflow[install:configure]
        self.assertIn("curl -fsS https://rclone.org/install.sh | sudo bash", install_block)
        self.assertIn("rclone version", install_block)
        self.assertIn("command -v rclone", install_block)
        configure_block = workflow[configure:claim]
        self.assertIn("secrets.RCLONE_CONFIG_ID", configure_block)
        self.assertIn("secrets.RCLONE_CONFIG_SECRET", configure_block)
        self.assertIn("secrets.RCLONE_REFRESH_TOKEN", configure_block)
        self.assertIn("python scripts/configure_rclone_from_secrets.py", configure_block)
        self.assertIn("python scripts/verify_drive_root.py", configure_block)
        self.assertIn("rclone listremotes", configure_block)
        self.assertIn("grep -Fx 'gdrive:'", configure_block)
        self.assertIn("inputs.run_queue == true", configure_block)

    def test_queue_claim_remains_manual_and_requires_separate_consents_and_exact_task(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "cloud-agent-runner.yml"
        ).read_text(encoding="utf-8")
        claim = workflow.split(
            "name: Run one Bridge process task if explicitly enabled", 1
        )[1]
        condition = claim.splitlines()[1]
        self.assertIn("github.event_name == 'workflow_dispatch'", condition)
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", condition)
        self.assertIn("inputs.run_queue == true", condition)
        self.assertIn("inputs.confirm_processing == true", condition)
        self.assertIn("inputs.confirm_drive_upload == true", condition)
        self.assertIn("inputs.task_id != ''", condition)
        self.assertIn("CLOUD_AGENT_TASK_ID: ${{ inputs.task_id }}", workflow)
        self.assertGreaterEqual(workflow.count("inputs.confirm_processing == true"), 6)

        validate = workflow.index("name: Validate explicit queue approvals and exact task ID")
        install = workflow.index("name: Install rclone for cloud Drive preflight")
        configure = workflow.index("name: Configure Google Drive for the cloud worker")
        self.assertLess(validate, install)
        self.assertLess(install, configure)
        self.assertIn("FIFO queue claims are disabled", workflow)

    def test_legacy_cloudflare_and_drive_workflows_are_archived(self):
        root = Path(__file__).resolve().parents[1]
        archived_files = {
            "deploy-autoclip-bridge-staging.yml": "Cloudflare Worker/D1 staging deployment is paused",
            "deploy-autoclip-bridge.yml": "Production Cloudflare Worker/D1 deployment is paused",
            "cloud-drive-test.yml": "Legacy Drive video test is paused",
        }
        for filename, notice in archived_files.items():
            active = root / ".github" / "workflows" / filename
            archived = root / ".github" / "legacy-workflows" / filename
            self.assertFalse(active.exists(), f"{filename} must not remain an active workflow")
            self.assertTrue(archived.is_file(), f"{filename} must be preserved in the archive")
            archived_content = archived.read_text(encoding="utf-8")
            self.assertIn("ARCHIVED", archived_content)
            self.assertIn(notice, archived_content)

        config = (root / "bridge" / "wrangler.staging.toml").read_text(
            encoding="utf-8"
        )
        self.assertIn('name = "autoclip-bridge-staging"', config)
        self.assertIn('database_name = "autoclip-bridge-staging-db"', config)


class TranscriptionCheckpointTests(unittest.TestCase):
    def test_round_trip_restores_only_matching_transcript(self):
        from scripts.transcription_checkpoint import (
            restore_transcription_checkpoint, write_transcription_checkpoint,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            srt, txt = root / "source.srt", root / "source.txt"
            srt.write_text("1\\n00:00:00,000 --> 00:00:01,000\\nHalo\\n", encoding="utf-8")
            txt.write_text("Halo\\n", encoding="utf-8")
            checkpoint_root = root / "checkpoints"
            write_transcription_checkpoint(
                checkpoint_root, "task-123", "job-123", "a" * 64, "id", srt, txt
            )
            restored_srt, restored_txt = root / "restored" / "transcript.srt", root / "restored" / "transcript.txt"
            self.assertTrue(restore_transcription_checkpoint(
                checkpoint_root, "task-123", "job-123", "a" * 64, "id",
                restored_srt, restored_txt,
            ))
            self.assertEqual(restored_srt.read_text(encoding="utf-8"), srt.read_text(encoding="utf-8"))
            self.assertEqual(restored_txt.read_text(encoding="utf-8"), txt.read_text(encoding="utf-8"))

    def test_rejects_wrong_source_or_task_identity(self):
        from scripts.transcription_checkpoint import (
            restore_transcription_checkpoint, write_transcription_checkpoint,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            srt, txt = root / "source.srt", root / "source.txt"
            srt.write_text("subtitle", encoding="utf-8")
            txt.write_text("text", encoding="utf-8")
            checkpoint_root = root / "checkpoints"
            write_transcription_checkpoint(checkpoint_root, "task-1", "job-1", "b" * 64, "id", srt, txt)
            self.assertFalse(restore_transcription_checkpoint(
                checkpoint_root, "task-2", "job-1", "b" * 64, "id",
                root / "out.srt", root / "out.txt",
            ))
            self.assertFalse(restore_transcription_checkpoint(
                checkpoint_root, "task-1", "job-1", "c" * 64, "id",
                root / "out.srt", root / "out.txt",
            ))

    def test_rejects_tampered_transcript(self):
        from scripts.transcription_checkpoint import (
            restore_transcription_checkpoint, write_transcription_checkpoint,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            srt, txt = root / "source.srt", root / "source.txt"
            srt.write_text("subtitle", encoding="utf-8")
            txt.write_text("text", encoding="utf-8")
            checkpoint_root = root / "checkpoints"
            checkpoint = write_transcription_checkpoint(
                checkpoint_root, "task-1", "job-1", "d" * 64, "id", srt, txt
            )
            (checkpoint / "transcript.srt").write_text("tampered", encoding="utf-8")
            self.assertFalse(restore_transcription_checkpoint(
                checkpoint_root, "task-1", "job-1", "d" * 64, "id",
                root / "out.srt", root / "out.txt",
            ))

    def test_refuses_to_overwrite_existing_checkpoint(self):
        from scripts.transcription_checkpoint import write_transcription_checkpoint
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            srt, txt = root / "source.srt", root / "source.txt"
            srt.write_text("subtitle", encoding="utf-8")
            txt.write_text("text", encoding="utf-8")
            checkpoint_root = root / "checkpoints"
            write_transcription_checkpoint(checkpoint_root, "task-1", "job-1", "e" * 64, "id", srt, txt)
            with self.assertRaises(FileExistsError):
                write_transcription_checkpoint(checkpoint_root, "task-1", "job-1", "e" * 64, "id", srt, txt)





class HarpStageCheckpointTests(unittest.TestCase):
    def test_round_trip_and_identity_validation(self):
        from scripts.pipeline.stage_checkpoint import load_harp_checkpoint, save_harp_checkpoint
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "job-1" / "harp_analysis.json"
            payload = {
                "candidates": [{"start": 1, "end": 5}],
                "sequences": [{"title": "hook"}],
                "story_report": {"candidate_count": 1},
            }
            save_harp_checkpoint(
                path, payload, task_id="task-1", job_id="job-1",
                source_sha256="a" * 64, transcript_sha256="b" * 64,
                analyzer_version="3.2",
            )
            restored = load_harp_checkpoint(
                path, task_id="task-1", job_id="job-1",
                source_sha256="a" * 64, transcript_sha256="b" * 64,
                analyzer_version="3.2",
            )
            self.assertEqual(restored, payload)
            self.assertIsNone(load_harp_checkpoint(
                path, task_id="task-2", job_id="job-1",
                source_sha256="a" * 64, transcript_sha256="b" * 64,
                analyzer_version="3.2",
            ))

    def test_rejects_tampered_payload(self):
        from scripts.pipeline.stage_checkpoint import load_harp_checkpoint, save_harp_checkpoint
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "harp_analysis.json"
            payload = {"candidates": [], "sequences": [], "story_report": {}}
            save_harp_checkpoint(
                path, payload, task_id="task-1", job_id="job-1",
                source_sha256="c" * 64, transcript_sha256="d" * 64,
                analyzer_version="3.2",
            )
            envelope = json.loads(path.read_text(encoding="utf-8"))
            envelope["payload"]["candidates"].append({"injected": True})
            path.write_text(json.dumps(envelope), encoding="utf-8")
            self.assertIsNone(load_harp_checkpoint(
                path, task_id="task-1", job_id="job-1",
                source_sha256="c" * 64, transcript_sha256="d" * 64,
                analyzer_version="3.2",
            ))

    def test_pipeline_resumes_editorial_stages_from_checkpoint_cache(self):
        from scripts.pipeline import full_pipeline as pipeline
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            video = root / "source.mp4"
            transcript = root / "transcript.srt"
            video.write_bytes(b"fake-video-for-unit-test")
            transcript.write_text("synthetic transcript", encoding="utf-8")
            old_checkpoint = root / "old-checkpoint" / "job-1"
            new_checkpoint = root / "new-checkpoint" / "job-1"
            valid_segments = [
                {"index": 1, "start": 0.0, "end": 2.0, "text": "Halo dunia"},
            ]
            discovery = {
                "status": "success", "ai_verified": True, "candidates": [],
                "rejected_candidates": [], "candidates_before": 0, "candidates_after": 0,
                "ai_provider_used": "groq", "fallback_reason": None,
            }
            campaign = {
                "status": "unavailable", "strategy": None,
                "execution_authorized": False, "drive_write_authorized": False,
            }
            with patch.object(pipeline, "parse_srt", return_value=valid_segments), \
                 patch.object(pipeline, "analyze_campaign", return_value=campaign), \
                 patch.object(pipeline, "discover_candidates", return_value=discovery) as discover, \
                 patch.object(pipeline, "verify_candidates") as verify, \
                 patch.object(pipeline, "render_all") as render:
                first = pipeline.run_pipeline(
                    video, transcript, root / "first-output",
                    job_id="job-1", max_clips=1, router=object(),
                    enable_visual_analysis=False,
                    checkpoint_dir=old_checkpoint,
                    checkpoint_identity={"task_id": "task-1", "source_sha256": "a" * 64},
                )
                second = pipeline.run_pipeline(
                    video, transcript, root / "second-output",
                    job_id="job-1", max_clips=1, router=object(),
                    enable_visual_analysis=False,
                    checkpoint_dir=new_checkpoint,
                    checkpoint_restore_dir=old_checkpoint,
                    checkpoint_identity={"task_id": "task-1", "source_sha256": "a" * 64},
                )
            self.assertEqual(first["status"], "completed_no_candidates")
            self.assertEqual(second["status"], "completed_no_candidates")
            self.assertTrue(first["stage_cache_enabled"])
            self.assertTrue(second["stage_cache_enabled"])
            self.assertIn("editorial_discovery", first["stage_cache"]["saved"])
            self.assertIn("editorial_discovery", second["stage_cache"]["restored"])
            self.assertEqual(discover.call_count, 1)
            verify.assert_not_called()
            render.assert_not_called()
            self.assertFalse((old_checkpoint / "harp_analysis.json").exists())
            self.assertFalse((new_checkpoint / "harp_analysis.json").exists())

    def test_refuses_to_overwrite_existing_harp_checkpoint(self):
        from scripts.pipeline.stage_checkpoint import save_harp_checkpoint
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "harp_analysis.json"
            payload = {"candidates": [], "sequences": [], "story_report": {}}
            kwargs = dict(
                task_id="task-1", job_id="job-1",
                source_sha256="e" * 64, transcript_sha256="f" * 64,
                analyzer_version="3.2",
            )
            save_harp_checkpoint(path, payload, **kwargs)
            with self.assertRaises(FileExistsError):
                save_harp_checkpoint(path, payload, **kwargs)

class CheckpointWorkflowContractTests(unittest.TestCase):
    def test_checkpoint_artifact_access_is_scoped_to_staging_runner(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "cloud-agent-runner.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("actions: read", workflow)
        self.assertIn("checkpoint_run_id", workflow)
        self.assertIn("actions/download-artifact@", workflow)
        self.assertIn("CLOUD_CHECKPOINT_DIR", workflow)
        self.assertIn("autoclip-transcription-checkpoints-${{ github.run_id }}", workflow)
        self.assertIn("retention-days: 3", workflow)

if __name__ == "__main__":
    unittest.main()

class DestinationPreflightOrderTests(unittest.TestCase):
    def test_drive_destination_is_checked_before_source_download(self):
        from scripts.cloud_runner import process

        events = []

        class HealthyHeartbeat:
            def check(self):
                return None

        def destination_preflight(job_id, heartbeat=None):
            events.append("destination_preflight")
            return False

        def stop_before_download(remote_path, heartbeat=None):
            events.append("source_capacity_check")
            raise RuntimeError("stop before source download")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("scripts.cloud_runner.INPUT", root / "input"), \
                 patch("scripts.cloud_runner.OUTPUT", root / "output"), \
                 patch("scripts.cloud_runner.remote_output_exists", side_effect=destination_preflight), \
                 patch("scripts.cloud_runner.ensure_local_space_for_source", side_effect=stop_before_download):
                with self.assertRaisesRegex(RuntimeError, "stop before source download"):
                    process(
                        {"id": "task-1", "payload": {"video": "source.mp4", "job_id": "job-1"}},
                        HealthyHeartbeat(),
                    )

        self.assertEqual(events, ["destination_preflight", "source_capacity_check"])


    def test_adv150_one_off_e2e_is_manual_and_double_gated(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "cloud-runner-adv150-staging.yml"
        ).read_text(encoding="utf-8")
        triggers = workflow.split("permissions:", 1)[0]
        self.assertIn("workflow_dispatch:", triggers)
        self.assertNotIn("  push:", triggers)
        job = workflow.split("process-approved-source:", 1)[1].split("runs-on:", 1)[0]
        self.assertIn("inputs.confirm_processing == true", job)
        self.assertIn("inputs.confirm_drive_upload == true", job)
        self.assertNotIn("secrets.RCLONE_CONFIG_CONTENT", workflow)
        self.assertIn("secrets.RCLONE_CONFIG_ID", workflow)
        self.assertIn("secrets.RCLONE_CONFIG_SECRET", workflow)
        self.assertIn("secrets.RCLONE_REFRESH_TOKEN", workflow)
        self.assertIn("python scripts/configure_rclone_from_secrets.py", workflow)
        self.assertNotIn("EXPIRED_PLACEHOLDER", workflow)

    def test_generic_staging_e2e_uses_validated_scoped_oauth_config(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "staging-e2e-adv150.yml"
        ).read_text(encoding="utf-8")
        self.assertNotIn("secrets.RCLONE_CONFIG_CONTENT", workflow)
        self.assertIn("secrets.RCLONE_CONFIG_ID", workflow)
        self.assertIn("secrets.RCLONE_CONFIG_SECRET", workflow)
        self.assertIn("secrets.RCLONE_REFRESH_TOKEN", workflow)
        self.assertIn("python scripts/configure_rclone_from_secrets.py", workflow)
        self.assertNotIn("EXPIRED_PLACEHOLDER", workflow)
        self.assertIn("python scripts/verify_drive_root.py", workflow)


class CloudRunnerSupervisorReportTests(unittest.TestCase):
    def test_transient_failure_writes_bounded_advisory_report_without_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (
                patch("scripts.cloud_runner.WORK", root),
                patch("scripts.cloud_runner.CHECKPOINTS", root / "checkpoints"),
                patch("scripts.cloud_runner.CHECKPOINT_RESTORE", root / "restore"),
                patch.dict(os.environ, {
                    "GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": "",
                }),
            ):
                set_active_stage("whisper_transcription")
                result = write_supervisor_failure_report(
                    {"id": "task-1", "attempt_count": 1},
                    TimeoutError("temporary network timeout"),
                )
                report = json.loads((root / "reports" / "supervisor_report.json").read_text())
        self.assertEqual(report["stage"], "whisper_transcription")
        self.assertEqual(report["action"], "retry_stage")
        self.assertTrue(report["bridge_retryable"])
        self.assertFalse(report["automatic_recovery_executed"])
        self.assertFalse(report["execution_authorized"])
        self.assertFalse(report["drive_write_authorized"])
        self.assertEqual(result["assistant_provider"], "local_fallback")

    def test_permanent_failure_stops_and_redacts_credentials_in_report(self):
        secret = "ghp_abcdefghijklmnopqrstuvwxyz1234567890"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (
                patch("scripts.cloud_runner.WORK", root),
                patch("scripts.cloud_runner.CHECKPOINTS", root / "checkpoints"),
                patch("scripts.cloud_runner.CHECKPOINT_RESTORE", root / "restore"),
                patch.dict(os.environ, {
                    "GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": "",
                }),
            ):
                set_active_stage("drive_upload")
                result = write_supervisor_failure_report(
                    {"id": "task-2", "attempt_count": 0},
                    RuntimeError(f"Authorization: Bearer {secret}"),
                )
                raw_report = (root / "reports" / "supervisor_report.json").read_text()
                report = json.loads(raw_report)
        self.assertEqual(report["action"], "stop_and_report")
        self.assertFalse(report["bridge_retryable"])
        self.assertNotIn(secret, raw_report)
        self.assertIn("[REDACTED]", raw_report)
        self.assertFalse(result["automatic_recovery_executed"])


class CloudFullPipelineDispatchGuardTests(unittest.TestCase):
    def test_full_pipeline_is_manual_staging_only_with_separate_consent(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "cloud-full-pipeline.yml").read_text(
            encoding="utf-8"
        )
        triggers = workflow.split("permissions:", 1)[0]
        self.assertIn("workflow_dispatch:", triggers)
        self.assertNotIn("  push:", triggers)
        self.assertNotIn("AUTOCLIP_APPROVED_RUN", workflow)
        job = workflow.split("  full-pipeline:", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", job)
        self.assertIn("inputs.confirm_processing == true", job)
        self.assertIn("AUTOCLIP_CONFIRM_DRIVE_UPLOAD: ${{ inputs.confirm_drive_upload }}", workflow)
        upload = workflow.split("name: Upload PIPELINE output to Google Drive", 1)[1]
        self.assertIn("if: inputs.confirm_drive_upload == true", upload)
        self.assertNotIn("github.event.head_commit", upload)
