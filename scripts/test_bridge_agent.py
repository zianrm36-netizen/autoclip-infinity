import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent))
import bridge_agent as Agent


class TestBridgeEndpointConfiguration(unittest.TestCase):
    def test_default_endpoint_is_production(self):
        self.assertEqual(Agent.DEFAULT_BASE_URL, "https://autoclip-bridge.zianrm36.workers.dev")

    def test_staging_endpoint_is_explicitly_allowed(self):
        with patch.object(
            Agent, "BASE_URL",
            "https://autoclip-bridge-staging.zianrm36.workers.dev",
        ):
            self.assertEqual(
                Agent.bridge_base_url(),
                "https://autoclip-bridge-staging.zianrm36.workers.dev",
            )

    def test_untrusted_or_non_https_endpoint_is_rejected(self):
        for value in (
            "http://autoclip-bridge-staging.zianrm36.workers.dev",
            "https://attacker.example",
            "https://autoclip-bridge-staging.zianrm36.workers.dev.evil.example",
        ):
            with self.subTest(value=value), patch.object(Agent, "BASE_URL", value):
                with self.assertRaisesRegex(Agent.FatalAgentError, "approved"):
                    Agent.bridge_base_url()


class TestSubmitConsent(unittest.TestCase):
    def test_legacy_submit_requires_all_three_explicit_consents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "source.mp4"
            video.write_bytes(b"video")
            with patch.object(Agent, "INPUT_DIR", root):
                for missing in (
                    "confirm_source_upload",
                    "confirm_processing",
                    "confirm_drive_upload",
                ):
                    payload = {
                        "video": video.name,
                        "confirm_source_upload": True,
                        "confirm_processing": True,
                        "confirm_drive_upload": True,
                    }
                    payload[missing] = False
                    with self.subTest(missing=missing):
                        with self.assertRaisesRegex(ValueError, "explicit.*consent"):
                            Agent.build_command({"action": "submit", "payload": payload})

    def test_legacy_submit_passes_only_explicitly_approved_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "source.mp4"
            video.write_bytes(b"video")
            payload = {
                "video": video.name,
                "confirm_source_upload": True,
                "confirm_processing": True,
                "confirm_drive_upload": True,
            }
            with patch.object(Agent, "INPUT_DIR", root):
                command = Agent.build_command({"action": "submit", "payload": payload})
        self.assertEqual(command[:2], ["submit", str(video)])
        self.assertEqual(command[2:], [
            "--confirm-source-upload",
            "--confirm-processing",
            "--confirm-drive-upload",
        ])


class TestAgentIdentity(unittest.TestCase):
    def test_identity_persists(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "agent_id"
            first = Agent.get_agent_id(path)
            second = Agent.get_agent_id(path)
            self.assertEqual(first, second)
            self.assertRegex(first, r"^[A-Za-z0-9._-]{1,64}$")

    def test_invalid_identity_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "agent_id"
            path.write_text("invalid identity!")
            with self.assertRaises(ValueError):
                Agent.get_agent_id(path)


class TestLeaseProtection(unittest.TestCase):
    def test_heartbeat_failure_stops_process(self):
        process = Mock()
        process.poll.return_value = None
        clock = iter([0, 61])
        heartbeat = Mock(side_effect=RuntimeError("lease expired"))

        with self.assertRaises(Agent.LeaseLostError):
            Agent.run_with_heartbeat(
                ["fake"], "TASK1", "token",
                heartbeat, heartbeat_interval=60,
                popen_factory=Mock(return_value=process),
                monotonic=lambda: next(clock),
                sleep=lambda _: None,
            )
        process.terminate.assert_called_once()
        process.wait.assert_called()

    def test_max_runtime_stops_process(self):
        process = Mock()
        process.poll.return_value = None
        clock = iter([0, 3601])

        with self.assertRaises(TimeoutError):
            Agent.run_with_heartbeat(
                ["fake"], "TASK1", "token",
                Mock(), max_runtime=3600,
                popen_factory=Mock(return_value=process),
                monotonic=lambda: next(clock),
                sleep=lambda _: None,
            )
        process.terminate.assert_called_once()
        process.wait.assert_called()

    def test_successful_process_returns_code(self):
        process = Mock()
        process.poll.side_effect = [None, 0]
        process.returncode = 0

        result = Agent.run_with_heartbeat(
            ["fake"], "TASK1", "token",
            Mock(), heartbeat_interval=60,
            popen_factory=Mock(return_value=process),
            monotonic=lambda: 0,
            sleep=lambda _: None,
        )
        self.assertEqual(result, 0)


class TestResultReporting(unittest.TestCase):
    def test_reconciles_lost_success_acknowledgement_without_duplicate_post(self):
        request_fn = Mock(side_effect=[
            {"task": {"id": "TASK-RESULT-001", "lease_token": "token"}},
            TimeoutError("response lost after Bridge commit"),
            {"task": {"status": "succeeded"}},
        ])
        with patch.object(Agent, "build_command", return_value=["list"]), patch.object(
            Agent, "run_with_heartbeat", return_value=0
        ):
            result = Agent.run_once("agent-test", request_fn=request_fn)

        self.assertEqual(result, (0, True, False))
        self.assertEqual(
            [call.args[:2] for call in request_fn.call_args_list],
            [
                ("POST", "/v1/agent/poll"),
                ("POST", "/v1/agent/tasks/TASK-RESULT-001/result"),
                ("GET", "/v1/tasks/TASK-RESULT-001"),
            ],
        )
        self.assertEqual(request_fn.call_count, 3)

    def test_retries_result_post_only_when_bridge_still_reports_running(self):
        calls = []
        def request_fn(method, path, body=None):
            calls.append((method, path))
            if method == "POST" and path == "/v1/agent/tasks/TASK-RESULT-002/result":
                if calls.count((method, path)) == 1:
                    raise TimeoutError("temporary network interruption")
                return {"task": {"status": "succeeded"}}
            if method == "GET":
                return {"task": {"status": "running"}}
            raise AssertionError(f"unexpected request: {method} {path}")

        with patch.object(Agent.time, "sleep"):
            report = Agent.report_result_with_retry(
                "TASK-RESULT-002", "token", "succeeded", request_fn=request_fn
            )

        self.assertEqual(report["task"]["status"], "succeeded")
        self.assertEqual(
            sum(1 for method, _ in calls if method == "POST"), 2
        )

    def test_does_not_repeat_result_when_bridge_reports_conflicting_terminal_state(self):
        request_fn = Mock(side_effect=[
            TimeoutError("response lost"),
            {"task": {"status": "failed"}},
        ])
        with self.assertRaisesRegex(RuntimeError, "unexpected state"):
            Agent.report_result_with_retry(
                "TASK-RESULT-003", "token", "succeeded", request_fn=request_fn
            )
        self.assertEqual(request_fn.call_count, 2)

    def test_reconciles_lost_failed_acknowledgement_without_duplicate_post(self):
        request_fn = Mock(side_effect=[
            TimeoutError("response lost after Bridge committed failure"),
            {"task": {"status": "failed"}},
        ])
        result = Agent.report_result_with_retry(
            "TASK-RESULT-004", "token", "failed",
            error="command_failed", request_fn=request_fn,
        )
        self.assertEqual(result["task"]["status"], "failed")
        self.assertEqual(request_fn.call_count, 2)
        self.assertEqual(
            request_fn.call_args_list[0].args,
            (
                "POST", "/v1/agent/tasks/TASK-RESULT-004/result",
                {
                    "status": "failed",
                    "lease_token": "token",
                    "error": "command_failed",
                    "retryable": False,
                },
            ),
        )

    def test_refuses_to_retry_when_bridge_status_cannot_be_verified(self):
        request_fn = Mock(side_effect=[
            TimeoutError("result acknowledgement lost"),
            ConnectionError("Bridge status endpoint unavailable"),
        ])
        with self.assertRaisesRegex(RuntimeError, "refusing to retry"):
            Agent.report_result_with_retry(
                "TASK-RESULT-005", "token", "succeeded",
                request_fn=request_fn,
            )
        self.assertEqual(request_fn.call_count, 2)
        self.assertEqual(
            [call.args[0] for call in request_fn.call_args_list],
            ["POST", "GET"],
        )

    def test_permanent_result_error_is_not_retried_even_if_task_is_running(self):
        request_fn = Mock(side_effect=[
            RuntimeError("Bridge HTTP 400"),
            {"task": {"status": "running"}},
        ])
        with self.assertRaisesRegex(RuntimeError, "Unable to confirm"):
            Agent.report_result_with_retry(
                "TASK-RESULT-006", "token", "failed",
                request_fn=request_fn,
            )
        self.assertEqual(request_fn.call_count, 2)


    def test_retryable_flag_is_set_for_transient_command_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "source.mp4"
            video.write_bytes(b"video")
            log_dir = root / "logs"
            request_fn = Mock(side_effect=[
                {"task": {"id": "TASK-RETRY-001", "lease_token": "token", "action": "process", "payload": {"video": video.name}}},
                {"task": {"status": "failed"}},
            ])

            def failed_command(*args, **kwargs):
                Path(kwargs["log_path"]).parent.mkdir(parents=True, exist_ok=True)
                Path(kwargs["log_path"]).write_text(
                    "temporary failure in name resolution"
                )
                return 7

            with patch.object(Agent, "INPUT_DIR", root), patch.object(
                Agent, "LOG_DIR", log_dir
            ), patch.object(Agent, "run_with_heartbeat", side_effect=failed_command):
                Agent.run_once("agent-test", request_fn=request_fn)

        result_body = request_fn.call_args_list[1].args[2]
        self.assertEqual(result_body["status"], "failed")
        self.assertIs(result_body["retryable"], True)

    def test_permanent_command_failure_is_not_marked_retryable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "source.mp4"
            video.write_bytes(b"video")
            request_fn = Mock(side_effect=[
                {"task": {"id": "TASK-RETRY-002", "lease_token": "token", "action": "process", "payload": {"video": video.name}}},
                {"task": {"status": "failed"}},
            ])

            def failed_command(*args, **kwargs):
                Path(kwargs["log_path"]).parent.mkdir(parents=True, exist_ok=True)
                Path(kwargs["log_path"]).write_text("quota exceeded")
                return 7

            with patch.object(Agent, "INPUT_DIR", root), patch.object(
                Agent, "LOG_DIR", root / "logs"
            ), patch.object(Agent, "run_with_heartbeat", side_effect=failed_command):
                Agent.run_once("agent-test", request_fn=request_fn)

        result_body = request_fn.call_args_list[1].args[2]
        self.assertIs(result_body["retryable"], False)

    def test_transient_agent_timeout_is_retryable_but_invalid_payload_is_not(self):
        self.assertTrue(Agent.is_retryable_failure(TimeoutError("command timed out")))
        self.assertFalse(Agent.is_retryable_failure(ValueError("invalid task payload")))



class TestContinuousWorker(unittest.TestCase):
    class StopAfterWaits:
        def __init__(self, limit):
            self.limit = limit
            self.waits = []

        def is_set(self):
            return False

        def wait(self, interval):
            self.waits.append(interval)
            return len(self.waits) >= self.limit

    def test_empty_queue_uses_exponential_backoff(self):
        stop = self.StopAfterWaits(2)

        with patch.object(
            Agent,
            "run_once",
            side_effect=[
                (0, False, False),
                (0, False, False),
            ],
        ) as run_once:
            result = Agent.run_worker(
                "agent-test",
                continuous=True,
                stop_event=stop,
                min_poll_interval=5,
                max_poll_interval=60,
            )

        self.assertEqual(result, 0)
        self.assertEqual(stop.waits, [5, 10])
        self.assertEqual(run_once.call_count, 2)

    def test_task_resets_poll_interval(self):
        stop = self.StopAfterWaits(2)

        with patch.object(
            Agent,
            "run_once",
            side_effect=[
                (0, False, False),
                (0, True, False),
                (0, False, False),
            ],
        ):
            result = Agent.run_worker(
                "agent-test",
                continuous=True,
                stop_event=stop,
                min_poll_interval=5,
                max_poll_interval=60,
            )

        self.assertEqual(result, 0)
        self.assertEqual(stop.waits, [5, 5])

    def test_shutdown_stops_active_process(self):
        process = Mock()
        process.poll.return_value = None
        stop = Mock()
        stop.is_set.return_value = True

        with self.assertRaises(Agent.WorkerShutdownError):
            Agent.run_with_heartbeat(
                ["fake"],
                "TASK1",
                "token",
                Mock(),
                popen_factory=Mock(return_value=process),
                stop_event=stop,
                sleep=lambda _: None,
            )

        process.terminate.assert_called_once()
        process.wait.assert_called()




class TestInstanceLock(unittest.TestCase):
    def test_second_instance_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.lock"
            first = Agent.acquire_instance_lock(path)
            try:
                with self.assertRaises(Agent.AgentAlreadyRunningError):
                    Agent.acquire_instance_lock(path)
            finally:
                first.close()

    def test_lock_can_be_reacquired_after_release(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.lock"
            first = Agent.acquire_instance_lock(path)
            first.close()

            second = Agent.acquire_instance_lock(path)
            try:
                self.assertTrue(path.is_file())
            finally:
                second.close()

    def test_lock_records_process_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.lock"
            handle = Agent.acquire_instance_lock(path)
            try:
                self.assertEqual(path.read_text(), str(Agent.os.getpid()))
            finally:
                handle.close()


class TestFatalAgentErrors(unittest.TestCase):
    def test_authentication_error_stops_continuous_worker(self):
        with patch.object(
            Agent, "run_once",
            side_effect=Agent.FatalAgentError("HTTP 401"),
        ) as run_once:
            result = Agent.run_worker(
                "agent-test",
                continuous=True,
                stop_event=None,
            )
        self.assertEqual(result, 2)
        run_once.assert_called_once()

    def test_http_401_is_fatal(self):
        error = Agent.urllib.error.HTTPError(
            "https://example.invalid", 401, "Unauthorized", {}, None
        )
        with tempfile.TemporaryDirectory() as directory:
            secret_file = Path(directory) / "secret"
            secret_file.write_text("test-secret")
            with patch.object(Agent, "SECRET_FILE", secret_file), patch.object(
                Agent.urllib.request, "urlopen", side_effect=error
            ):
                with self.assertRaises(Agent.FatalAgentError):
                    Agent.request("GET", "/test")

    def test_empty_secret_is_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            secret_file = Path(directory) / "secret"
            secret_file.write_text("")
            with patch.object(Agent, "SECRET_FILE", secret_file):
                with self.assertRaises(Agent.FatalAgentError):
                    Agent.request("GET", "/test")


    def test_heartbeat_auth_error_remains_fatal_and_stops_process(self):
        process = Mock()
        process.poll.return_value = None

        with self.assertRaises(Agent.FatalAgentError):
            Agent.run_with_heartbeat(
                ["fake"], "TASK1", "token",
                Mock(side_effect=Agent.FatalAgentError("HTTP 401")),
                heartbeat_interval=1,
                popen_factory=Mock(return_value=process),
                monotonic=Mock(side_effect=[0, 2]),
                sleep=lambda _: None,
            )

        process.terminate.assert_called_once()
        process.wait.assert_called()

    def test_run_once_does_not_report_result_after_fatal_heartbeat(self):
        request_fn = Mock(return_value={
            "task": {"id": "TASK1", "lease_token": "token"}
        })

        with patch.object(Agent, "build_command", return_value=["fake"]), patch.object(
            Agent, "run_with_heartbeat",
            side_effect=Agent.FatalAgentError("HTTP 401")
        ):
            with self.assertRaises(Agent.FatalAgentError):
                Agent.run_once("agent-test", request_fn=request_fn)

        request_fn.assert_called_once_with(
            "POST", "/v1/agent/poll", {"agent_id": "agent-test"}
        )



    def test_run_once_executes_list_heartbeats_and_reports_success(self):
        request_fn = Mock(side_effect=[
            {
                "task": {
                    "id": "TASK-LIST-001",
                    "lease_token": "mock-lease-token",
                    "action": "list",
                    "payload": {},
                }
            },
            {"ok": True},
            {"task": {"status": "succeeded"}},
        ])

        def fake_run(command, task_id, token, heartbeat, **kwargs):
            self.assertEqual(
                command,
                [sys.executable, str(Agent.CLI), "list"],
            )
            self.assertEqual(task_id, "TASK-LIST-001")
            self.assertEqual(token, "mock-lease-token")
            heartbeat(task_id, token)
            return 0

        with patch.object(
            Agent, "run_with_heartbeat", side_effect=fake_run
        ) as run_mock:
            result = Agent.run_once(
                "agent-test", request_fn=request_fn
            )

        self.assertEqual(result, (0, True, False))
        run_mock.assert_called_once()

        self.assertEqual(
            request_fn.call_args_list,
            [
                unittest.mock.call(
                    "POST",
                    "/v1/agent/poll",
                    {"agent_id": "agent-test"},
                ),
                unittest.mock.call(
                    "POST",
                    "/v1/agent/tasks/TASK-LIST-001/heartbeat",
                    {"lease_token": "mock-lease-token"},
                ),
                unittest.mock.call(
                    "POST",
                    "/v1/agent/tasks/TASK-LIST-001/result",
                    {
                        "status": "succeeded",
                        "lease_token": "mock-lease-token",
                        "result": {"returncode": 0},
                    },
                ),
            ],
        )

if __name__ == "__main__":
    unittest.main()
