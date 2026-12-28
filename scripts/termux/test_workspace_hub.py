import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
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

    def test_status_panel_is_read_only_and_reports_unknown_drive_separately(self):
        from scripts.termux.projects.autoclip.main import format_system_status
        rendered = format_system_status(True, [{
            "workflowName": "Pipeline Tests",
            "status": "completed",
            "conclusion": "success",
            "headBranch": "feat/drive-file-explorer",
            "createdAt": "2026-12-26T10:00:00Z",
        }], None)
        self.assertIn("GitHub CLI: TERHUBUNG", rendered)
        self.assertIn("Pipeline Tests: completed / success", rendered)
        self.assertIn("Belum ada inventaris Drive", rendered)
        self.assertNotIn("GOOGLE DRIVE: TERHUBUNG", rendered)
        self.assertIn("Tidak ada render", rendered)

    def test_status_panel_reports_cached_drive_inventory_counts(self):
        from scripts.termux.projects.autoclip.main import format_system_status
        inventory = {
            "schema_version": 1,
            "checked_at": "2026-12-26T10:00:00+00:00",
            "folders": {"INPUT": {"files": [{}]}, "OUTPUT": {"files": []}},
        }
        rendered = format_system_status(True, [], inventory)
        self.assertIn("Pemeriksaan terakhir:", rendered)
        self.assertIn("INPUT: 1 file", rendered)
        self.assertNotIn("OUTPUT: 0 file", rendered)
        self.assertNotIn("OUTPUT file listing", rendered)

    def test_status_button_uses_read_only_system_summary(self):
        panel = (Path(__file__).parent / "projects" / "autoclip" / "main.py").read_text(encoding="utf-8")
        self.assertIn("def system_status()", panel)
        self.assertIn('lambda: system_status()[:5000]', panel)

    def test_render_audit_gui_summary_is_compact_and_shows_blockers(self):
        from scripts.termux.projects.autoclip.main import format_render_audit_summary
        report = """AUDIT RENDER — PEMERIKSAAN READ-ONLY

✓ Login GitHub aktif.
✓ Workflow: manual workflow trigger.
✗ Workflow: staging/test-branch guard belum terverifikasi.
✗ Inventaris Drive belum dimuat di sesi panel ini.

Tidak ada video yang diunduh atau diproses. Workflow tidak dijalankan.

HASIL: BELUM SIAP UNTUK AKTIVASI
• Kontrak workflow tidak lengkap: staging/test-branch guard.
• Inventaris Drive belum tersedia."""
        summary = format_render_audit_summary(report)
        self.assertIn("Pemeriksaan yang lolos: 2", summary)
        self.assertIn("Pemeriksaan yang gagal: 2", summary)
        self.assertIn("Status keamanan RENDER: BELUM SIAP", summary)
        self.assertIn("Langkah berikutnya:", summary)
        self.assertIn("Inventaris Drive belum dimuat", summary)
        self.assertIn("Tidak ada render atau upload dijalankan.", summary)

    def test_render_audit_is_read_only_and_checks_full_source_contract(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        workflow = """on:
  workflow_dispatch:
    inputs:
      job_id:
        type: string
      video_file:
        type: string
      producer_blueprint_json:
        type: string
        default: ""
      campaign_brief_file:
        type: string
        default: ""
      confirm_processing:
        default: false
      confirm_drive_upload:
        default: false
jobs:
  full-pipeline:
    if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/cloud-agent-integration-staging' && inputs.confirm_processing == true && github.event.repository.visibility == 'private'
    steps:
      - name: Validate exact source
        run: |
          if [[ "$(basename "$VIDEO_FILE")" != "$VIDEO_FILE" ]]; then exit 1; fi
          if ! rclone lsf "gdrive:INPUT" --files-only | grep -Fx -- "$VIDEO_FILE" >/dev/null; then exit 1; fi
          if [[ "$(basename "$CAMPAIGN_BRIEF_FILE")" != "$CAMPAIGN_BRIEF_FILE" ]]; then exit 1; fi
          if ! rclone lsf "gdrive:INPUT" --files-only | grep -Fx -- "$CAMPAIGN_BRIEF_FILE" >/dev/null; then exit 1; fi
          if [[ "$BRIEF_BYTES" -gt 15728640 ]]; then exit 1; fi
          if grep -Fx -- "$JOB_ID/" <<< "$OUTPUT_DIRS" >/dev/null; then exit 1; fi
      - name: Extract campaign brief
        run: python scripts/pipeline/campaign_brief_ingest.py
      - name: Save cloud artifacts
        if: always() && github.event.repository.visibility == 'private'
        uses: actions/upload-artifact@v4
      - name: Upload
        if: inputs.confirm_drive_upload == true
"""
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            if args[:2] == ["auth", "status"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            if args and args[0] == "api":
                import base64
                encoded = base64.b64encode(workflow.encode("utf-8")).decode("ascii")
                return subprocess.CompletedProcess(args, 0, encoded, "")
            raise AssertionError(f"Unexpected command: {args}")
        with patch.object(panel, "_gh", side_effect=fake_gh), patch.object(
            panel, "DRIVE_INVENTORY", None
        ):
            rendered = panel.render_readiness_audit()
        self.assertIn("manual workflow trigger", rendered)
        self.assertIn("processing approval gate", rendered)
        self.assertIn("separate upload approval", rendered)
        self.assertIn("AI Producer blueprint input compatibility", rendered)
        self.assertIn("campaign brief input compatibility", rendered)
        self.assertIn("campaign brief extraction compatibility", rendered)
        self.assertIn("BELUM SIAP UNTUK AKTIVASI", rendered)
        self.assertIn("workflow tidak dijalankan", rendered.lower())
        self.assertEqual(len(calls), 2)
        self.assertFalse(any("workflow" in call and "run" in call for call in calls))

    def test_render_audit_blocks_when_workflow_guard_is_missing(self):
        from scripts.termux.projects.autoclip import main as panel
        import base64
        import subprocess
        def fake_gh(args, timeout=30):
            if args[:2] == ["auth", "status"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            encoded = base64.b64encode("workflow_dispatch:\\n".encode("utf-8")).decode("ascii")
            return subprocess.CompletedProcess(args, 0, encoded, "")
        with patch.object(panel, "_gh", side_effect=fake_gh), patch.object(
            panel, "DRIVE_INVENTORY", None
        ):
            rendered = panel.render_readiness_audit()
        self.assertIn("staging/test-branch guard belum terverifikasi", rendered)
        self.assertIn("BELUM SIAP UNTUK AKTIVASI", rendered)

    def test_full_pipeline_is_staging_only_and_requires_processing_consent(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "cloud-full-pipeline.yml").read_text(encoding="utf-8")
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", workflow)
        self.assertIn("inputs.confirm_processing == true", workflow)
        self.assertIn("confirm_drive_upload:", workflow)
        self.assertIn("if: inputs.confirm_drive_upload == true", workflow)
        self.assertIn("client_public_key_b64:", workflow)
        self.assertIn("producer_blueprint_json:", workflow)
        self.assertIn("producer_blueprint=producer_blueprint", workflow)
        self.assertIn("performance_report.json", workflow)
        self.assertIn("measured_real_time_factor", workflow)
        self.assertIn("remote_source_preflight_seconds", workflow)
        self.assertIn("local_source_preflight_seconds", workflow)
        self.assertIn("campaign_brief_download_seconds", workflow)
        self.assertIn("campaign_brief_ocr_setup_seconds", workflow)
        self.assertIn("campaign_brief_extraction_seconds", workflow)
        self.assertIn("estimated_processing_seconds_for_60min_source", workflow)

    def test_panel_render_control_is_connected_and_requires_two_separate_consents(self):
        panel = (Path(__file__).parent / "projects" / "autoclip" / "main.py").read_text(encoding="utf-8")
        self.assertIn("def dispatch_full_pipeline(", panel)
        self.assertIn("def save_producer_blueprint(", panel)
        self.assertIn("def load_producer_blueprint(", panel)
        self.assertIn("def show_render_dialog(", panel)
        self.assertIn("producer_blueprint_json=", panel)
        self.assertIn("lambda: dispatch_full_pipeline(", panel)
        self.assertIn("confirm_processing=true", panel)
        self.assertIn("confirm_drive_upload=", panel)
        self.assertIn("upload_approved = False", panel)
        self.assertIn("if \"HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS.\" not in audit:", panel)
        self.assertNotIn("Render belum diaktifkan", panel)
        self.assertIn("def open_actions()", panel)
        self.assertIn("def start_drive_inventory()", panel)
        self.assertNotIn("status.settext(refresh_drive_inventory()", panel)
        self.assertIn("action_lock = threading.Lock()", panel)
        self.assertIn("threading.Thread(target=worker, daemon=True).start()", panel)
        self.assertIn("lambda: refresh_drive_inventory()[:12000]", panel)
        self.assertIn("Memeriksa Drive (read-only)...", panel)

    def test_render_dialog_uses_native_source_selection_and_explicit_optional_checkboxes(self):
        import sys
        from types import SimpleNamespace
        from scripts.termux.projects.autoclip import main as panel

        state = {}
        class View:
            def __init__(self, activity, text="", parent=None, *args, **kwargs):
                self.text = text
                self.id = text
                state[text] = self
            def settext(self, text):
                self.text = text
            def settextsize(self, size):
                pass
            def setmargin(self, margin):
                pass
        class Activity:
            def __init__(self, connection, dialog=False):
                self.finished = False
            def finish(self):
                self.finished = True
            def toast(self, message):
                state["toast"] = message
        class Connection:
            def events(self):
                return iter([
                    SimpleNamespace(type="click", value={"id": "source.mp4"}),
                    SimpleNamespace(type="click", value={"id": "PROSES VIDEO"}),
                ])
        fake_gui = SimpleNamespace(
            Activity=Activity,
            LinearLayout=View,
            NestedScrollView=View,
            TextView=View,
            Button=View,
            Checkbox=View,
            Event=SimpleNamespace(click="click", destroy="destroy"),
        )
        with patch.object(panel, "available_input_files", return_value=(["source.mp4"], None)), \
             patch.object(panel, "available_campaign_brief_files", return_value=([], None)), \
             patch.object(panel, "load_producer_blueprint", return_value=None), \
             patch.dict(sys.modules, {"termuxgui": fake_gui}):
            result = panel.show_render_dialog(Connection())
        self.assertEqual(result, ("source.mp4", False, False, ""))

    def test_render_dialog_returns_upload_and_blueprint_only_when_the_user_checks_them(self):
        import sys
        from types import SimpleNamespace
        from scripts.termux.projects.autoclip import main as panel

        upload_label = "Saya juga menyetujui upload hasil ke Drive OUTPUT (persetujuan terpisah)"
        blueprint_label = "Gunakan blueprint AI Producer terakhir (bukti sumber akan divalidasi ulang)"
        state = {}
        class View:
            def __init__(self, activity, text="", parent=None, *args, **kwargs):
                self.text = text
                self.id = text
                state[text] = self
            def settext(self, text):
                self.text = text
            def settextsize(self, size):
                pass
            def setmargin(self, margin):
                pass
        class Activity:
            def __init__(self, connection, dialog=False):
                pass
            def finish(self):
                pass
            def toast(self, message):
                state["toast"] = message
        class Connection:
            def events(self):
                return iter([
                    SimpleNamespace(type="click", value={"id": "source.mp4"}),
                    SimpleNamespace(type="click", value={"id": upload_label, "set": True}),
                    SimpleNamespace(type="click", value={"id": blueprint_label, "set": True}),
                    SimpleNamespace(type="click", value={"id": "PROSES VIDEO"}),
                ])
        fake_gui = SimpleNamespace(
            Activity=Activity,
            LinearLayout=View,
            NestedScrollView=View,
            TextView=View,
            Button=View,
            Checkbox=View,
            Event=SimpleNamespace(click="click", destroy="destroy"),
        )
        with patch.object(panel, "available_input_files", return_value=(["source.mp4"], None)), \
             patch.object(panel, "available_campaign_brief_files", return_value=([], None)), \
             patch.object(panel, "load_producer_blueprint", return_value={"schema_version": 1, "clips": [{}]}), \
             patch.dict(sys.modules, {"termuxgui": fake_gui}):
            result = panel.show_render_dialog(Connection())
        self.assertEqual(result, ("source.mp4", True, True, ""))

    def test_render_dialog_allows_explicit_optional_campaign_brief_selection(self):
        import sys
        from types import SimpleNamespace
        from scripts.termux.projects.autoclip import main as panel

        state = {}
        class View:
            def __init__(self, activity, text="", parent=None, *args, **kwargs):
                self.text = text
                self.id = text
                state[text] = self
            def settext(self, text):
                self.text = text
            def settextsize(self, size):
                pass
            def setmargin(self, margin):
                pass
        class Activity:
            def __init__(self, connection, dialog=False):
                pass
            def finish(self):
                pass
            def toast(self, message):
                state["toast"] = message
        class Connection:
            def events(self):
                return iter([
                    SimpleNamespace(type="click", value={"id": "source.mp4"}),
                    SimpleNamespace(type="click", value={"id": "brief.pdf"}),
                    SimpleNamespace(type="click", value={"id": "PROSES VIDEO"}),
                ])
        fake_gui = SimpleNamespace(
            Activity=Activity, LinearLayout=View, NestedScrollView=View,
            TextView=View, Button=View, Checkbox=View,
            Event=SimpleNamespace(click="click", destroy="destroy"),
        )
        with patch.object(panel, "available_input_files", return_value=(["source.mp4"], None)), \
             patch.object(panel, "available_campaign_brief_files", return_value=(["brief.pdf"], None)), \
             patch.object(panel, "load_producer_blueprint", return_value=None), \
             patch.dict(sys.modules, {"termuxgui": fake_gui}):
            result = panel.show_render_dialog(Connection())
        self.assertEqual(result, ("source.mp4", False, False, "brief.pdf"))

    def test_campaign_brief_inventory_filters_supported_root_level_files(self):
        from scripts.termux.projects.autoclip import main as panel
        now = datetime.now(timezone.utc)
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected", "checked_at": now.isoformat(),
            "folders": {"INPUT": {"files": [
                {"path": "source.mp4", "name": "source.mp4"},
                {"path": "brief.pdf", "name": "brief.pdf"},
                {"path": "brief.txt", "name": "brief.txt"},
                {"path": "photo.webp", "name": "photo.webp"},
                {"path": "unsupported.docx", "name": "unsupported.docx"},
                {"path": "nested/hidden.pdf", "name": "hidden.pdf"},
            ]}},
        }
        self.assertEqual(
            panel.available_campaign_brief_files(inventory),
            (["brief.pdf", "brief.txt", "photo.webp"], None),
        )

    def test_dispatch_uses_exact_fresh_input_and_keeps_drive_upload_off_by_default(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        now = datetime.now(timezone.utc)
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected", "checked_at": now.isoformat(),
            "folders": {"INPUT": {"files": [
                {"path": "source.mp4", "name": "source.mp4"},
                {"path": "brief.pdf", "name": "brief.pdf"},
                {"path": "nested/ignored.mp4", "name": "ignored.mp4"},
            ]}},
        }
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "workflow dispatch created", "")
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "render_readiness_audit",
            return_value="HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS.",
        ), patch.object(panel, "_gh", side_effect=fake_gh):
            self.assertEqual(panel.available_input_files(), (["source.mp4"], None))
            result = panel.dispatch_full_pipeline("source.mp4")
        self.assertIn("tanpa upload Drive", result)
        self.assertEqual(len(calls), 1)
        args = calls[0]
        self.assertEqual(args[:5], ["workflow", "run", "cloud-full-pipeline.yml", "--repo", panel.REPO])
        self.assertIn("--ref", args)
        self.assertIn("confirm_processing=true", args)
        self.assertIn("confirm_drive_upload=false", args)
        self.assertIn("video_file=source.mp4", args)

    def test_dispatch_passes_only_an_exact_optional_campaign_brief_file(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "folders": {"INPUT": {"files": [
                {"path": "source.mp4", "name": "source.mp4"},
                {"path": "brief.pdf", "name": "brief.pdf"},
            ]}},
        }
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "created", "")
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "render_readiness_audit",
            return_value="HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS.",
        ), patch.object(panel, "_gh", side_effect=fake_gh):
            result = panel.dispatch_full_pipeline("source.mp4", campaign_brief_file="brief.pdf")
            blocked = panel.dispatch_full_pipeline("source.mp4", campaign_brief_file="../brief.pdf")
        self.assertIn("memakai brief brief.pdf", result)
        self.assertIn("campaign_brief_file=brief.pdf", calls[0])
        self.assertIn("Campaign brief harus", blocked)
        self.assertEqual(len(calls), 1)

    def test_ai_producer_blueprint_is_saved_and_loaded_from_private_local_file(self):
        from scripts.termux.projects.autoclip import main as panel
        blueprint = {
            "schema_version": 1,
            "campaign_type": "restoration_transformation",
            "clips": [{"category": "HOOK"}],
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "last-blueprint.json"
            self.assertTrue(panel.save_producer_blueprint(blueprint, path))
            self.assertEqual(panel.load_producer_blueprint(path), blueprint)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_dispatch_can_attach_saved_ai_producer_blueprint_only_when_selected(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "folders": {"INPUT": {"files": [{"path": "source.mp4", "name": "source.mp4"}]}},
        }
        blueprint = {"schema_version": 1, "campaign_type": "general", "clips": [{"category": "HOOK"}]}
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "created", "")
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "render_readiness_audit",
            return_value="HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS.",
        ), patch.object(panel, "load_producer_blueprint", return_value=blueprint), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "_gh", side_effect=fake_gh):
            panel.dispatch_full_pipeline("source.mp4", use_latest_blueprint=True)
        blueprint_arg = next(value for value in calls[0] if value.startswith("producer_blueprint_json="))
        self.assertEqual(json.loads(blueprint_arg.split("=", 1)[1]), blueprint)

    def test_dispatch_upload_requires_explicit_separate_true_value(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "folders": {"INPUT": {"files": [{"path": "source.mp4", "name": "source.mp4"}]}},
        }
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "created", "")
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "render_readiness_audit",
            return_value="HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS.",
        ), patch.object(panel, "_gh", side_effect=fake_gh):
            panel.dispatch_full_pipeline("source.mp4", confirm_drive_upload=True)
        self.assertIn("confirm_drive_upload=true", calls[0])

    def test_dispatch_blocks_stale_unknown_or_unsafe_source_without_workflow(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        now = datetime.now(timezone.utc)
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": (now - timedelta(days=2)).isoformat(),
            "folders": {"INPUT": {"files": [{"path": "source.mp4", "name": "source.mp4"}]}},
        }
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "_gh") as gh:
            self.assertIn("kedaluwarsa", panel.dispatch_full_pipeline("source.mp4").lower())
            inventory["checked_at"] = now.isoformat()
            self.assertIn("tidak cocok", panel.dispatch_full_pipeline("other.mp4").lower())
            self.assertIn("nama file persis", panel.dispatch_full_pipeline("../source.mp4").lower())
            self.assertIn("nama file persis", panel.dispatch_full_pipeline("bad\nname.mp4").lower())
            gh.assert_not_called()

    def test_dispatch_blocks_when_static_workflow_audit_does_not_pass(self):
        from scripts.termux.projects.autoclip import main as panel
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "folders": {"INPUT": {"files": [{"path": "source.mp4", "name": "source.mp4"}]}},
        }
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(
            panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "render_readiness_audit", return_value="HASIL: BELUM SIAP UNTUK AKTIVASI"
        ), patch.object(panel, "_gh") as gh:
            self.assertIn("diblokir", panel.dispatch_full_pipeline("source.mp4").lower())
            gh.assert_not_called()

    def test_legacy_sensitive_workflows_remain_blocked_on_public_repo(self):
        root = Path(__file__).resolve().parents[2] / ".github" / "workflows"
        protected = [
            "cloud-agent-runner.yml",
            "cloud-runner-adv150-staging.yml",
            "drive-readonly-diagnostics.yml",
            "rclone-quick-setup.yml",
            "read-only-media-validation.yml",
            "source-capacity-preflight.yml",
            "staging-e2e-adv150.yml",
            "youtube-url-drive-import.yml",
        ]
        for name in protected:
            with self.subTest(workflow=name):
                workflow = (root / name).read_text(encoding="utf-8")
                self.assertIn("github.event.repository.visibility == 'private'", workflow)

    def test_ai_producer_chat_uses_encrypted_response_artifact_on_public_repo(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ai-producer-chat.yml").read_text(encoding="utf-8")
        self.assertIn("client_public_key_b64:", workflow)
        self.assertIn("ai-producer-chat-result-encrypted", workflow)
        self.assertNotIn("github.event.repository.visibility == 'private'", workflow)
        self.assertNotIn("name: ai-producer-chat-result\\n", workflow)

    def test_public_repository_allows_encrypted_render_dispatch(self):
        from scripts.termux.projects.autoclip import main as panel
        import subprocess
        inventory = {
            "schema_version": 1, "drive_root": "AUTOCLIP_INFINITY",
            "connection_status": "connected",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "folders": {"INPUT": {"files": [{"path": "source.mp4", "name": "source.mp4"}]}},
        }
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "workflow dispatch created", "")
        with patch.object(panel, "DRIVE_INVENTORY", inventory), patch.object(panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "save_render_request_state", return_value=True), patch.object(
            panel, "render_readiness_audit", return_value="HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS."
        ), patch.object(panel, "_gh", side_effect=fake_gh):
            dispatch = panel.dispatch_full_pipeline("source.mp4")
        self.assertIn("Workflow produksi dikirim", dispatch)
        self.assertTrue(any(any(value.startswith("client_public_key_b64=") for value in call) for call in calls))
        self.assertTrue(any(any(value == "confirm_drive_upload=false" for value in call) for call in calls))

    def test_ai_chat_reads_only_the_newly_dispatched_workflow_run(self):
        from scripts.termux.projects.autoclip import main as panel
        import json
        import subprocess
        calls = []
        def fake_gh(args, timeout=30):
            calls.append(args)
            if args[:2] == ["run", "list"]:
                runs = [
                    {"databaseId": 100, "status": "completed", "conclusion": "success",
                     "headBranch": panel.DRIVE_REF, "createdAt": "2026-12-26T10:00:00Z"},
                ]
                if len([call for call in calls if call[:2] == ["run", "list"]]) > 1:
                    runs.insert(0, {
                        "databaseId": 101, "status": "completed", "conclusion": "success",
                        "headBranch": panel.DRIVE_REF, "createdAt": "2026-12-26T10:00:01Z",
                        "url": "https://github.com/example/run/101",
                    })
                return subprocess.CompletedProcess(args, 0, json.dumps(runs), "")
            if args[:2] == ["workflow", "run"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            if args[:2] == ["run", "download"]:
                output_dir = Path(args[args.index("--dir") + 1])
                (output_dir / "ai-producer-chat-result.json.gpg").write_bytes(b"encrypted")
                return subprocess.CompletedProcess(args, 0, "", "")
            raise AssertionError(f"Unexpected command: {args}")
        def fake_decrypt(encrypted_path, output_path):
            output_path.write_text(json.dumps({"status": "ok", "reply": "Jawaban terbaru"}), encoding="utf-8")
        with patch.object(panel, "ensure_transfer_keypair", return_value="-----BEGIN PGP PUBLIC KEY BLOCK-----\\npublic\\n"), patch.object(panel, "save_render_request_state", return_value=True), patch.object(
            panel, "decrypt_transfer_artifact", side_effect=fake_decrypt
        ), patch.object(panel, "_gh", side_effect=fake_gh), patch.object(panel.time, "sleep", return_value=None):
            reply = panel.request_ai_producer_reply([{"role": "user", "content": "Halo"}], wait_seconds=30)
        self.assertEqual(reply, "Jawaban terbaru")
        download_call = next(call for call in calls if call[:2] == ["run", "download"])
        self.assertEqual(download_call[2], "101")
        dispatch_call = next(call for call in calls if call[:2] == ["workflow", "run"])
        self.assertTrue(any("conversation_json=" in value for value in dispatch_call))
        self.assertTrue(any("client_public_key_b64=" in value for value in dispatch_call))


    def test_latest_render_result_is_decrypted_and_saved_locally(self):
        from scripts.termux.projects.autoclip import main as panel
        import io
        import subprocess
        import tarfile
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            now = datetime.now(timezone.utc).replace(microsecond=0)
            state = {
                "schema_version": 1,
                "job_id": "AUTOCLIP-TEST123",
                "requested_at": now.isoformat(),
                "downloaded": False,
            }
            def fake_gh(args, timeout=30):
                if args[:2] == ["run", "list"]:
                    return subprocess.CompletedProcess(args, 0, json.dumps([{
                        "databaseId": 55, "status": "completed", "conclusion": "success",
                        "headBranch": panel.DRIVE_REF, "createdAt": now.isoformat(),
                        "displayTitle": "AUTOCLIP RENDER AUTOCLIP-TEST123",
                        "url": "https://github.com/example/run/55",
                    }]), "")
                if args[:2] == ["run", "download"]:
                    folder = Path(args[args.index("--dir") + 1])
                    (folder / "autoclip-result.tar.gz.gpg").write_bytes(b"encrypted")
                    return subprocess.CompletedProcess(args, 0, "", "")
                raise AssertionError(args)
            def fake_decrypt(encrypted, archive, **kwargs):
                with tarfile.open(archive, "w:gz") as tar:
                    payload = b"mp4-data"
                    info = tarfile.TarInfo("PIPELINE/clips/clip_01.mp4")
                    info.size = len(payload)
                    tar.addfile(info, io.BytesIO(payload))
            with patch.object(panel, "load_render_request_state", return_value=state), patch.object(
                panel, "_gh", side_effect=fake_gh
            ), patch.object(panel, "decrypt_transfer_artifact", side_effect=fake_decrypt), patch.object(
                panel, "OUTPUTS_DIR", root / "outputs"
            ), patch.object(panel, "save_render_request_state", return_value=True):
                result = panel.download_latest_pipeline_result()
            self.assertIn("Berhasil mengambil 1 video MP4", result)
            self.assertTrue((root / "outputs" / "AUTOCLIP-TEST123" / "PIPELINE" / "clips" / "clip_01.mp4").is_file())

    def test_autoclip_gui_uses_six_nonredundant_controls(self):
        panel = (Path(__file__).parent / 'projects' / 'autoclip' / 'main.py').read_text(encoding='utf-8')
        self.assertIn('("PROJECT", "DRIVE ↻", "STATUS")', panel)
        self.assertIn('("HASIL", "AUDIT RENDER", "RENDER")', panel)
        self.assertNotIn('(\"KODE\", \"LOGIN\"', panel)
        self.assertNotIn('elif selected == \"INPUT\":', panel)
        self.assertIn('elif selected == \"HASIL\":', panel)
        self.assertIn('elif selected == \"DRIVE ↻\":', panel)
        self.assertIn('lambda: refresh_drive_inventory()[:12000]', panel)
        self.assertIn('elif selected == \"AUDIT RENDER\":', panel)
        self.assertIn('elif selected == \"RENDER\":', panel)
    def test_drive_preflight_is_staging_only_and_read_only(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "drive-source-preflight.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/cloud-agent-integration-staging'", workflow)
        self.assertIn("inputs.client_public_key_b64 != ''", workflow)
        self.assertIn("client_public_key_b64:", workflow)
        self.assertIn("drive-inventory.json.gpg", workflow)
        self.assertIn("drive-inventory-encrypted", workflow)
        self.assertNotIn("github.event.repository.visibility == 'private'", workflow)
        self.assertNotIn('print(f"{name}_FILE:', workflow)
        self.assertIn('"rclone", "lsjson"', workflow)
        self.assertIn('for folder in ("INPUT",)', workflow)
        self.assertNotIn('for folder in ("INPUT", "OUTPUT")', workflow)
        self.assertIn("${{ secrets.RCLONE_REFRESH_TOKEN }}", workflow)
        self.assertNotIn("rclone copy ", workflow)
        self.assertNotIn("rclone delete", workflow)
    def test_cloud_pipeline_publishes_only_encrypted_results_for_public_repo(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "cloud-full-pipeline.yml").read_text(encoding="utf-8")
        self.assertIn("actions/upload-artifact@", workflow)
        self.assertIn("client_public_key_b64:", workflow)
        self.assertIn("autoclip-full-pipeline-result-encrypted", workflow)
        self.assertNotIn("name: autoclip-full-pipeline-result\n", workflow)
        self.assertNotIn("github.event.repository.visibility == 'private'", workflow)

    def test_full_pipeline_relay_is_owner_guarded_encrypted_and_input_only(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "staging-full-pipeline-dispatch-relay.yml").read_text(encoding="utf-8")
        self.assertIn('github.actor == \'zianrm36-netizen\'', workflow)
        self.assertIn('vars.AUTOCLIP_CLIENT_PUBLIC_KEY_B64', workflow)
        self.assertIn('gpg --batch --show-keys', workflow)
        self.assertIn('cloud-full-pipeline.yml', workflow)
        self.assertIn('tikmate.app_7713142697971797268.mp4', workflow)
        self.assertIn('confirm_processing: "true"', workflow)
        self.assertIn('confirm_drive_upload: "false"', workflow)
        self.assertNotIn('confirm_drive_upload: "true"', workflow)
        self.assertNotIn('gdrive:OUTPUT', workflow)
        self.assertIn('".autoclip/dispatch/pipeline-trigger.txt"', workflow)

    def test_panel_drive_control_refreshes_read_only_inventory(self):
        panel = (Path(__file__).parent / "projects" / "autoclip" / "main.py").read_text(encoding="utf-8")
        self.assertIn("def start_drive_inventory()", panel)
        self.assertIn("ensure_transfer_keypair()", panel)
        self.assertIn("publish_transfer_public_key(public_key)", panel)
        self.assertIn("AUTOCLIP_CLIENT_PUBLIC_KEY_B64", panel)
        self.assertIn('DRIVE_REF = "cloud-agent-integration-staging"', panel)
        self.assertIn("publish_transfer_public_key(public_key)", panel)
        self.assertIn("AUTOCLIP_CLIENT_PUBLIC_KEY_B64", panel)
        self.assertIn('DRIVE_REF = "cloud-agent-integration-staging"', panel)
        self.assertIn("decrypt_transfer_artifact(", panel)
        self.assertIn("drive-inventory-encrypted", panel)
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
