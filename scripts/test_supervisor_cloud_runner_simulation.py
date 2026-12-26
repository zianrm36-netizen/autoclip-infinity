"""End-to-end, offline tests for Cloud Runner -> AI Supervisor failure reporting."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import cloud_runner


class FakeHeartbeat:
    def __init__(self, task_id: str, lease_token: str):
        self.task_id = task_id
        self.lease_token = lease_token

    def start(self):
        return None

    def close(self):
        return None


class CloudRunnerSupervisorFailureSimulationTests(unittest.TestCase):
    def _run_failure(self, exc: Exception):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)

        with (
            patch.object(cloud_runner, "WORK", root),
            patch.object(cloud_runner, "CHECKPOINTS", root / "checkpoints"),
            patch.object(cloud_runner, "CHECKPOINT_RESTORE", root / "restore"),
            patch.object(cloud_runner, "expected_task_id_from_env", return_value=None),
            patch.object(cloud_runner, "api", return_value={
                "task": {
                    "id": "simulation-task-001",
                    "lease_token": "fake-lease-token",
                    "attempt_count": 1,
                }
            }),
            patch.object(cloud_runner, "Heartbeat", FakeHeartbeat),
            patch.object(cloud_runner, "prepare_runtime", return_value=None),
            patch.object(cloud_runner, "process", side_effect=exc),
            patch.object(cloud_runner, "report_failure_with_retry", return_value=True) as report_failure,
            patch.dict(os.environ, {
                "GROQ_API_KEY": "",
                "GEMINI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
            }),
        ):
            exit_code = cloud_runner.main()

        report_path = root / "reports" / "supervisor_report.json"
        self.assertTrue(report_path.is_file(), "Cloud Runner did not publish supervisor_report.json")
        raw = report_path.read_text(encoding="utf-8")
        report = json.loads(raw)
        artifact_dir = os.environ.get("SUPERVISOR_SIMULATION_ARTIFACT_DIR")
        if artifact_dir:
            destination = Path(artifact_dir)
            destination.mkdir(parents=True, exist_ok=True)
            filename = (
                "transient-retry-stage.json"
                if report.get("action") == "retry_stage"
                else "permanent-stop-and-report.json"
            )
            (destination / filename).write_text(raw, encoding="utf-8")
        return exit_code, report, raw, report_failure

    def test_timeout_flows_through_main_and_publishes_retry_advisory(self):
        exit_code, report, raw, report_failure = self._run_failure(
            TimeoutError("temporary network timeout")
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(report["stage"], "runtime_setup")
        self.assertEqual(report["action"], "retry_stage")
        self.assertEqual(report["reason_code"], "transient_failure_no_checkpoint")
        self.assertTrue(report["bridge_retryable"])
        self.assertFalse(report["automatic_recovery_executed"])
        self.assertFalse(report["execution_authorized"])
        self.assertFalse(report["drive_write_authorized"])
        self.assertEqual(report["assistant_provider"], "local_fallback")
        report_failure.assert_called_once()
        self.assertTrue(report_failure.call_args.kwargs["retryable"])
        self.assertNotIn("fake-lease-token", raw)

    def test_authorization_failure_stops_and_redacts_secret_end_to_end(self):
        secret = "ghp_abcdefghijklmnopqrstuvwxyz1234567890"
        exit_code, report, raw, report_failure = self._run_failure(
            RuntimeError(f"Authorization: Bearer {secret}")
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(report["action"], "stop_and_report")
        self.assertEqual(report["reason_code"], "non_retryable_provider_or_request_error")
        self.assertFalse(report["bridge_retryable"])
        self.assertFalse(report["automatic_recovery_executed"])
        self.assertFalse(report["execution_authorized"])
        self.assertFalse(report["drive_write_authorized"])
        self.assertNotIn(secret, raw)
        self.assertIn("[REDACTED]", raw)
        report_failure.assert_called_once()
        self.assertFalse(report_failure.call_args.kwargs["retryable"])


if __name__ == "__main__":
    unittest.main()
