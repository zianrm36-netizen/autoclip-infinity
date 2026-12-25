import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).parent / "workspace_hub.py"
SPEC = importlib.util.spec_from_file_location("workspace_hub", MODULE_PATH)
workspace_hub = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workspace_hub)


class WorkspaceHubRegistryTests(unittest.TestCase):
    def test_first_run_creates_default_autoclip_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "projects.json"
            with patch.object(workspace_hub, "CONFIG_DIR", root), patch.object(
                workspace_hub, "REGISTRY", registry
            ):
                projects = workspace_hub.load_projects()
                self.assertEqual([p["id"] for p in projects], ["autoclip-infinity"])
                self.assertTrue(registry.exists())

    def test_registry_filters_disabled_or_invalid_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "projects.json"
            registry.write_text(
                json.dumps([
                    {"id": "one", "name": "Project One", "enabled": True},
                    {"id": "two", "name": "Project Two", "enabled": False},
                    {"name": "Missing ID"},
                ]),
                encoding="utf-8",
            )
            with patch.object(workspace_hub, "CONFIG_DIR", root), patch.object(
                workspace_hub, "REGISTRY", registry
            ):
                projects = workspace_hub.load_projects()
                self.assertEqual([p["id"] for p in projects], ["one"])

    def test_github_login_gate_accepts_existing_session(self):
        with patch.object(workspace_hub.shutil, "which", return_value="/usr/bin/gh"), patch.object(
            workspace_hub.subprocess, "run"
        ) as run:
            run.return_value.returncode = 0
            self.assertTrue(workspace_hub.require_github_login())
            run.assert_called_once()

    def test_github_login_gate_runs_browser_login_and_verifies(self):
        with patch.object(workspace_hub.shutil, "which", return_value="/usr/bin/gh"), patch.object(
            workspace_hub.subprocess, "run"
        ) as run:
            run.side_effect = [
                type("Result", (), {"returncode": 1})(),
                type("Result", (), {"returncode": 0})(),
                type("Result", (), {"returncode": 0})(),
            ]
            self.assertTrue(workspace_hub.require_github_login())
            self.assertEqual(run.call_count, 3)
            self.assertIn("login", run.call_args_list[1].args[0])

    def test_github_login_gate_blocks_when_gh_missing(self):
        with patch.object(workspace_hub.shutil, "which", return_value=None):
            self.assertFalse(workspace_hub.require_github_login())

    def test_github_login_gate_blocks_when_browser_login_fails(self):
        with patch.object(workspace_hub.shutil, "which", return_value="/usr/bin/gh"), patch.object(
            workspace_hub.subprocess, "run"
        ) as run:
            run.side_effect = [
                type("Result", (), {"returncode": 1})(),
                type("Result", (), {"returncode": 1})(),
            ]
            self.assertFalse(workspace_hub.require_github_login())

    def test_save_projects_writes_valid_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "projects.json"
            expected = [{"id": "demo", "name": "Demo", "enabled": True}]
            with patch.object(workspace_hub, "CONFIG_DIR", root), patch.object(
                workspace_hub, "REGISTRY", registry
            ):
                workspace_hub.save_projects(expected)
                self.assertEqual(json.loads(registry.read_text()), expected)
                self.assertFalse(registry.with_suffix(".tmp").exists())


if __name__ == "__main__":
    unittest.main()
