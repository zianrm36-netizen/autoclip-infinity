"""Tests for the advisory-only AUTOCLIP AI Supervisor."""
import unittest

from scripts.ai_supervisor import (
    ALLOWED_ACTIONS,
    decide_recovery,
    supervise_event,
)


class AISupervisorPolicyTests(unittest.TestCase):
    def test_success_continues(self):
        result = decide_recovery({"stage": "transcription", "status": "success"})
        self.assertEqual(result["action"], "continue")

    def test_timeout_resumes_checkpoint(self):
        result = decide_recovery({
            "stage": "render", "status": "timeout",
            "checkpoint_available": True, "retry_count": 0, "max_retries": 2,
        })
        self.assertEqual(result["action"], "resume_checkpoint")

    def test_transient_failure_retries_without_checkpoint(self):
        result = decide_recovery({
            "stage": "transcription", "status": "network_error",
            "checkpoint_available": False, "retry_count": 1, "max_retries": 2,
        })
        self.assertEqual(result["action"], "retry_stage")

    def test_retry_budget_exhaustion_stops(self):
        result = decide_recovery({
            "status": "timeout", "retry_count": 2, "max_retries": 2,
        })
        self.assertEqual(result["action"], "stop_and_report")

    def test_quota_wait_is_bounded(self):
        result = decide_recovery({
            "status": "rate_limited", "retry_after_seconds": 900,
        })
        self.assertEqual(result["action"], "wait_for_quota")
        self.assertEqual(result["wait_seconds"], 300)

    def test_auth_failure_is_not_retried(self):
        result = decide_recovery({"status": "unauthorized"})
        self.assertEqual(result["action"], "stop_and_report")

    def test_unknown_status_fails_closed(self):
        result = decide_recovery({"status": "mystery"})
        self.assertEqual(result["action"], "stop_and_report")

    def test_rejects_invalid_retry_counters(self):
        with self.assertRaises(ValueError):
            decide_recovery({"status": "timeout", "retry_count": True})

    def test_no_ai_router_uses_local_advice(self):
        result = supervise_event({"stage": "render", "status": "timeout"})
        self.assertEqual(result["assistant_provider"], "local_fallback")
        self.assertIn(result["action"], ALLOWED_ACTIONS)

    def test_ai_never_grants_execution_or_drive_authority(self):
        result = supervise_event({"stage": "upload", "status": "success"})
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])


if __name__ == "__main__":
    unittest.main()
