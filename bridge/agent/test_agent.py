"""Unit tests for the safe Ubuntu Bridge agent."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.agent import agent


class AgentTaskTests(unittest.TestCase):
    def test_diagnostics_returns_basic_runtime_metadata(self):
        result = agent.execute_task({"action": "agent_diagnostics", "payload": {}}, Path("."))
        self.assertEqual(result["agent_version"], agent.VERSION)
        self.assertTrue(result["repo_path_configured"])
        self.assertNotIn("environment", result)

    def test_diagnostics_rejects_extra_payload(self):
        with self.assertRaises(agent.AgentError):
            agent.execute_task({"action": "agent_diagnostics", "payload": {"dump_env": True}}, Path("."))

    def test_repo_status_uses_fixed_read_only_git_command(self):
        expected = {"exit_code": 0, "output": "## branch", "truncated": False}
        with patch.object(agent, "run_fixed", return_value=expected) as run:
            result = agent.execute_task({"action": "repo_status", "payload": {}}, Path("/repo"))
        self.assertEqual(result, expected)
        run.assert_called_once_with(["git", "status", "--short", "--branch"], Path("/repo"), timeout=20)

    def test_remote_command_payload_is_rejected(self):
        with self.assertRaises(agent.AgentError):
            agent.execute_task({"action": "run_tests", "payload": {"suite": "router", "command": "touch /tmp/pwned"}}, Path("."))

    def test_unknown_suite_is_rejected(self):
        with self.assertRaises(agent.AgentError):
            agent.execute_task({"action": "run_tests", "payload": {"suite": "shell"}}, Path("."))

    def test_all_suite_includes_agent_tests(self):
        with patch.object(agent, "run_fixed", return_value={"exit_code": 0, "output": "", "truncated": False}):
            with patch.object(agent, "execute_task", wraps=agent.execute_task) as execute:
                result = agent.execute_task({"action": "run_tests", "payload": {"suite": "all"}}, Path("."))
        suites = [call.args[0]["payload"]["suite"] for call in execute.call_args_list[1:]]
        self.assertEqual(suites, ["router", "harp", "pipeline", "cli", "bridge", "agent"])
        self.assertEqual(len(result["suites"]), 6)

    def test_child_process_does_not_receive_secrets(self):
        with patch.dict(os.environ, {"AUTCLIP_BRIDGE_SECRET": "must-not-leak", "GITHUB_TOKEN": "also-secret", "SAFE_TEST_FLAG": "visible"}, clear=False):
            with patch.object(agent.subprocess, "run") as run:
                run.return_value.stdout = "ok"
                run.return_value.returncode = 0
                agent.run_fixed(["python", "--version"], Path("."))
        child_env = run.call_args.kwargs["env"]
        self.assertNotIn("AUTCLIP_BRIDGE_SECRET", child_env)
        self.assertNotIn("GITHUB_TOKEN", child_env)
        self.assertEqual(child_env["SAFE_TEST_FLAG"], "visible")

    def test_invalid_bridge_url_is_rejected_before_network(self):
        with patch.dict(os.environ, {"AUTCLIP_BRIDGE_URL": "https://user:pass@example.com?token=x", "AUTCLIP_BRIDGE_SECRET": "secret", "AUTCLIP_REPO_PATH": str(Path.cwd())}, clear=True):
            with patch("sys.argv", ["agent.py", "--once"]):
                self.assertEqual(agent.main(), 2)


if __name__ == "__main__":
    unittest.main()
