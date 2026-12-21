import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).parent))
import bridge_agent as Agent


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


if __name__ == "__main__":
    unittest.main()
