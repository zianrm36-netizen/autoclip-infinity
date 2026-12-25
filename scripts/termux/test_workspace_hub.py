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

    def test_gui_activity_is_created_before_loading_project_registry(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        gui = source[source.index("def run_gui"):source.index("\ndef main")]
        self.assertLess(gui.index("activity = tg.Activity(connection)"), gui.index("projects = load_projects()"))

    def test_gui_starts_project_before_closing_workspace_hub(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        launch = source.index("                    launch_project(project)", source.index("def run_gui"))
        finish = source.index("                    activity.finish()", launch)
        self.assertLess(launch, finish)

    def test_project_launch_does_not_trigger_github_login(self):
        project = {"id": "demo", "name": "Demo", "launch": ["python", "-c", "pass"]}
        with patch.object(workspace_hub.subprocess, "Popen") as popen, patch.object(
            workspace_hub.subprocess, "run"
        ) as run:
            workspace_hub.launch_project(project)
            popen.assert_called_once()
            run.assert_not_called()

    def test_existing_autoclip_registry_migrates_to_dedicated_panel(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "projects.json"
            panel = root / "projects" / "autoclip" / "main.py"
            panel.parent.mkdir(parents=True)
            panel.write_text("# panel", encoding="utf-8")
            registry.write_text(json.dumps([{
                "id": "autoclip-infinity",
                "name": "AUTOCLIP INFINITY",
                "launch": ["python", str(root / "old-main.py")],
                "enabled": True,
            }]), encoding="utf-8")
            with patch.object(workspace_hub, "CONFIG_DIR", root), patch.object(
                workspace_hub, "REGISTRY", registry
            ), patch.object(workspace_hub, "AUTOCLIP_PANEL", panel):
                projects = workspace_hub.load_projects()
            self.assertEqual(projects[0]["launch"], ["python", str(panel)])

    def test_full_pipeline_is_staging_only_and_requires_processing_consent(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "cloud-full-pipeline.yml").read_text(encoding="utf-8")
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", workflow)
        self.assertIn("inputs.confirm_processing == true", workflow)
        self.assertIn("confirm_drive_upload:", workflow)
        self.assertIn("if: inputs.confirm_drive_upload == true", workflow)

    def test_panel_keeps_render_disabled_and_actions_navigation_read_only(self):
        panel = (Path(__file__).parent / "projects" / "autoclip" / "main.py").read_text(encoding="utf-8")
        self.assertIn("Render belum diaktifkan", panel)
        self.assertIn("def open_actions()", panel)
        self.assertIn("def start_drive_inventory()", panel)
        self.assertNotIn("status.settext(refresh_drive_inventory()", panel)
        self.assertIn("action_lock = threading.Lock()", panel)
        self.assertIn("threading.Thread(target=worker, daemon=True).start()", panel)
        self.assertIn("lambda: refresh_drive_inventory()[:12000]", panel)
        self.assertIn("Menjalankan pemeriksaan Drive dan menunggu hasil...", panel)
    def test_drive_preflight_is_staging_only_and_read_only(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "drive-source-preflight.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", workflow)
        self.assertIn('"rclone", "lsjson"', workflow)
        self.assertIn('for folder in ("INPUT", "OUTPUT")', workflow)
        self.assertIn("actions/upload-artifact@", workflow)
        self.assertIn("${{ secrets.RCLONE_REFRESH_TOKEN }}", workflow)
        self.assertNotIn("rclone copy ", workflow)
        self.assertNotIn("rclone delete", workflow)
    def test_panel_drive_control_refreshes_read_only_inventory(self):
        panel = (Path(__file__).parent / "projects" / "autoclip" / "main.py").read_text(encoding="utf-8")
        self.assertIn("def start_drive_inventory()", panel)
        self.assertIn("def check_drive_inventory()", panel)
        self.assertIn("def format_drive_inventory(", panel)
        self.assertIn('"workflow", "run"', panel)
        self.assertIn('"run", "download"', panel)
        self.assertIn("DRIVE ↻", panel)
        self.assertNotIn("rclone copy", panel)
        self.assertNotIn("rclone delete", panel)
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
