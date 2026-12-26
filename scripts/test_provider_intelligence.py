"""Tests for credential-safe AI Supervisor provider intelligence."""
import unittest

from scripts.provider_intelligence import (
    MAX_PROVIDER_ATTEMPTS,
    build_provider_plan,
    classify_provider_outcome,
    configured_providers,
)


class ProviderConfigurationTests(unittest.TestCase):
    def test_detects_only_presence_and_never_returns_secret_values(self):
        secret = "ghp_" + "x" * 36
        result = configured_providers({
            "GROQ_API_KEY": secret,
            "GEMINI_API_KEY": "",
            "OPENROUTER_API_KEY": "configured",
            "ZAI_API_KEY": "zai-secret-value",
        })
        self.assertEqual(result, ["groq", "openrouter", "zai"])
        self.assertNotIn(secret, str(result))
        self.assertNotIn("configured", str(result))
        self.assertNotIn("zai-secret-value", str(result))

    def test_empty_environment_has_no_candidates(self):
        self.assertEqual(configured_providers({}), [])

    def test_plan_respects_configured_order_and_attempt_budget(self):
        result = build_provider_plan(
            configured=["groq", "gemini", "openrouter", "zai"],
            order=["gemini", "groq", "openrouter", "zai"],
            max_attempts=2,
        )
        self.assertEqual(result["next_candidates"], ["gemini", "groq"])
        self.assertEqual(result["provider_calls_executed"], 0)

    def test_plan_skips_attempted_and_disabled_providers(self):
        result = build_provider_plan(
            configured=["groq", "gemini", "openrouter", "zai"],
            attempted=["groq"],
            disabled=["gemini"],
        )
        self.assertEqual(result["next_candidates"], ["openrouter", "zai"])

    def test_plan_caps_attempts_at_four(self):
        result = build_provider_plan(
            configured=["groq", "gemini", "openrouter", "zai"],
            max_attempts=99,
        )
        self.assertEqual(result["attempt_budget"], MAX_PROVIDER_ATTEMPTS)
        self.assertEqual(len(result["next_candidates"]), 4)

    def test_invalid_provider_or_budget_fails_closed(self):
        with self.assertRaises(ValueError):
            build_provider_plan(configured=["unknown"])
        with self.assertRaises(ValueError):
            build_provider_plan(configured=["groq"], max_attempts=-1)

    def test_rate_limit_recommends_cooldown_and_failover(self):
        result = classify_provider_outcome(429)
        self.assertEqual(result["category"], "rate_limited")
        self.assertEqual(result["recommended_action"], "cooldown_then_try_next")

    def test_auth_failure_disables_provider(self):
        result = classify_provider_outcome(403)
        self.assertEqual(result["recommended_action"], "disable_provider_and_try_next")

    def test_timeout_and_server_error_failover(self):
        self.assertEqual(classify_provider_outcome(None)["recommended_action"], "try_next_provider")
        self.assertEqual(classify_provider_outcome(503)["recommended_action"], "try_next_provider")
        self.assertEqual(classify_provider_outcome(200, timed_out=True)["category"], "timeout")

    def test_bad_request_stops_instead_of_repeating(self):
        self.assertEqual(classify_provider_outcome(400)["recommended_action"], "stop_and_report")

    def test_success_and_all_outcomes_keep_authority_disabled(self):
        for status in (200, 429, 401, 500, 400, None):
            result = classify_provider_outcome(status)
            self.assertFalse(result["execution_authorized"])
            self.assertFalse(result["drive_write_authorized"])
            self.assertEqual(result["provider_calls_executed"], 0)


if __name__ == "__main__":
    unittest.main()
