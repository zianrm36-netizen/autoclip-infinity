#!/usr/bin/env python3
"""Tests for autoclip_cli (M6.1)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import autoclip_cli as CLI


class TestLoadEnvFile(unittest.TestCase):
    def test_missing_file_returns_zero(self):
        with tempfile.TemporaryDirectory() as td:
            result = CLI.load_env_file(Path(td) / "nope.env")
            self.assertEqual(result, 0)

    def test_loads_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            p.write_text("# comment\nFOO=bar\nBAZ=qux\n\nQUX=123\n")
            with patch.dict(CLI.os.environ, {}, clear=False):
                count = CLI.load_env_file(p)
                self.assertEqual(count, 3)
                self.assertEqual(CLI.os.environ["FOO"], "bar")
                self.assertEqual(CLI.os.environ["QUX"], "123")

    def test_skips_invalid_lines(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            p.write_text("no_equals_here\nGOOD=value\n# comment\n\n")
            count = CLI.load_env_file(p)
            self.assertEqual(count, 1)


class TestJobsStore(unittest.TestCase):
    def test_load_jobs_missing_file(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                self.assertEqual(CLI.load_jobs(), {})

    def test_load_jobs_corrupt_file(self):
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "jobs.json"
            jf.write_text("not valid json {{{")
            with patch.object(CLI, "JOBS_FILE", jf):
                self.assertEqual(CLI.load_jobs(), {})

    def test_save_jobs_atomic(self):
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "jobs.json"
            with patch.object(CLI, "JOBS_FILE", jf):
                CLI.save_jobs({"J1": {"status": "ok"}})
                self.assertTrue(jf.exists())
                data = json.loads(jf.read_text())
                self.assertEqual(data["J1"]["status"], "ok")

    def test_record_job_new(self):
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "jobs.json"
            with patch.object(CLI, "JOBS_FILE", jf):
                j = CLI.record_job("J1", video="v.mp4", status="triggered")
                self.assertEqual(j["video"], "v.mp4")
                self.assertEqual(j["status"], "triggered")
                self.assertIn("created_at", j)
                self.assertIn("updated_at", j)
                loaded = CLI.get_job("J1")
                self.assertEqual(loaded["video"], "v.mp4")

    def test_record_job_upsert_preserves_created(self):
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "jobs.json"
            with patch.object(CLI, "JOBS_FILE", jf):
                j1 = CLI.record_job("J1", video="v.mp4", status="triggered")
                created_first = j1["created_at"]
                j2 = CLI.record_job("J1", status="fetched")
                self.assertEqual(j2["created_at"], created_first)
                self.assertEqual(j2["status"], "fetched")
                self.assertEqual(j2["video"], "v.mp4")

    def test_get_job_missing(self):
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "jobs.json"
            with patch.object(CLI, "JOBS_FILE", jf):
                self.assertIsNone(CLI.get_job("NOPE"))


class TestGetConfig(unittest.TestCase):
    def test_saved_gh_login_is_preferred_and_env_tokens_are_sanitized(self):
        with patch.dict(CLI.os.environ, {
            "GITHUB_TOKEN": "stale-token",
            "GH_TOKEN": "stale-gh-token",
        }, clear=False):
            with patch(
                "scripts.autoclip_cli.subprocess.run",
                return_value=MagicMock(stdout="saved-gh-token\n"),
            ) as run:
                cfg = CLI.get_config()

        self.assertEqual(cfg["github_token"], "saved-gh-token")
        child_env = run.call_args.kwargs["env"]
        self.assertNotIn("GITHUB_TOKEN", child_env)
        self.assertNotIn("GH_TOKEN", child_env)

    def test_environment_token_is_ci_fallback(self):
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_ci"}, clear=False):
            with patch(
                "scripts.autoclip_cli.subprocess.run",
                side_effect=FileNotFoundError,
            ):
                cfg = CLI.get_config()
        self.assertEqual(cfg["github_token"], "ghp_ci")

    def test_missing_authentication_exits(self):
        with patch.dict(CLI.os.environ, {}, clear=False):
            CLI.os.environ.pop("GITHUB_TOKEN", None)
            CLI.os.environ.pop("GH_TOKEN", None)
            with patch(
                "scripts.autoclip_cli.subprocess.run",
                side_effect=FileNotFoundError,
            ):
                with self.assertRaises(SystemExit) as ctx:
                    CLI.get_config()
        self.assertIn("gh auth login", str(ctx.exception))

    def test_with_overrides(self):
        with patch.dict(CLI.os.environ, {
            "GITHUB_TOKEN": "ghp_xxx",
            "GITHUB_REPO": "me/myrepo",
            "DRIVE_REMOTE": "drive2:FOO",
        }, clear=False):
            with patch(
                "scripts.autoclip_cli.subprocess.run",
                side_effect=FileNotFoundError,
            ):
                cfg = CLI.get_config()
        self.assertEqual(cfg["github_repo"], "me/myrepo")
        self.assertEqual(cfg["drive_remote"], "drive2:FOO")


class TestGitHubHelpers(unittest.TestCase):
    def test_trigger_success_204(self):
        with patch("scripts.autoclip_cli.requests.post") as post:
            post.return_value = MagicMock(status_code=204, text="")
            ok, err = CLI.github_trigger_workflow("t", "o/r", "w.yml", "main", {"a": "b"})
            self.assertTrue(ok)
            self.assertEqual(err, "")
            self.assertEqual(post.call_args[0][0],
                             "https://api.github.com/repos/o/r/actions/workflows/w.yml/dispatches")

    def test_trigger_fail_403(self):
        with patch("scripts.autoclip_cli.requests.post") as post:
            post.return_value = MagicMock(status_code=403, text="Forbidden")
            ok, err = CLI.github_trigger_workflow("t", "o/r", "w.yml", "main", {})
            self.assertFalse(ok)
            self.assertIn("403", err)

    def test_trigger_network_error(self):
        import requests as _r
        with patch("scripts.autoclip_cli.requests.post") as post:
            post.side_effect = _r.ConnectionError("dns")
            ok, err = CLI.github_trigger_workflow("t", "o/r", "w.yml", "main", {})
            self.assertFalse(ok)
            self.assertIn("network error", err)

    def test_list_runs_success(self):
        with patch("scripts.autoclip_cli.requests.get") as get:
            get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"workflow_runs": [{"id": 1, "status": "completed"}]},
            )
            runs = CLI.github_list_runs("t", "o/r", "w.yml")
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["id"], 1)

    def test_list_runs_non_200(self):
        with patch("scripts.autoclip_cli.requests.get") as get:
            get.return_value = MagicMock(status_code=401, json=lambda: {})
            self.assertEqual(CLI.github_list_runs("t", "o/r", "w.yml"), [])

    def test_list_runs_network_error(self):
        import requests as _r
        with patch("scripts.autoclip_cli.requests.get") as get:
            get.side_effect = _r.ConnectionError()
            self.assertEqual(CLI.github_list_runs("t", "o/r", "w.yml"), [])


class TestRcloneHelpers(unittest.TestCase):
    def test_upload_missing_local(self):
        ok, err = CLI.rclone_upload(Path("/nonexistent/file.mp4"), "drive:x")
        self.assertFalse(ok)
        self.assertIn("local file not found", err)

    def test_upload_success(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "v.mp4"
            f.write_bytes(b"x")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = CLI.rclone_upload(f, "drive:INPUT/v.mp4")
                self.assertIn("--immutable", run.call_args_list[-1].args[0])
                self.assertTrue(ok)

    def test_upload_refuses_existing_remote_file(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "v.mp4"
            f.write_bytes(b"x")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stdout="v.mp4\n", stderr="")
                ok, err = CLI.rclone_upload(f, "drive:INPUT/v.mp4")
                self.assertFalse(ok)
                self.assertIn("refusing to overwrite", err)
                self.assertEqual(run.call_count, 1)

    def test_upload_fails_closed_when_destination_cannot_be_checked(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "v.mp4"
            f.write_bytes(b"x")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=1, stdout="", stderr="Drive unavailable")
                ok, err = CLI.rclone_upload(f, "drive:INPUT/v.mp4")
                self.assertFalse(ok)
                self.assertIn("Drive unavailable", err)
                self.assertEqual(run.call_count, 1)

    def test_upload_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "v.mp4"
            f.write_bytes(b"x")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=1, stderr="rclone failed")
                ok, err = CLI.rclone_upload(f, "drive:INPUT/v.mp4")
                self.assertFalse(ok)
                self.assertIn("rclone failed", err)

    def test_download_success(self):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "out"
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = CLI.rclone_download("drive:x", dst)
                self.assertTrue(ok)
                self.assertTrue(dst.exists())


class TestValidateJobId(unittest.TestCase):
    def test_valid_ids(self):
        for jid in ["JOB-001", "AUTO-20261220-153000", "test_123", "ABC.def", "a"]:
            self.assertTrue(CLI._validate_job_id(jid), f"should be valid: {jid}")

    def test_invalid_ids(self):
        for jid in ["", "has space", "semi;colon", "slash/path", "q?mark", "new\\nline", "-bad", ".bad", "_bad", "A" * 101]:
            self.assertFalse(CLI._validate_job_id(jid), f"should be invalid: {jid}")


class TestCmdList(unittest.TestCase):
    def test_empty(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                with patch("builtins.print") as p:
                    rc = CLI.cmd_list(MagicMock())
                    self.assertEqual(rc, 0)
                    printed = " ".join(str(call.args[0]) for call in p.call_args_list)
                    self.assertIn("No local jobs", printed)

    def test_with_jobs(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                CLI.record_job("J1", video="a.mp4", status="triggered")
                CLI.record_job("J2", video="b.mp4", status="fetched")
                with patch("builtins.print") as p:
                    rc = CLI.cmd_list(MagicMock())
                    self.assertEqual(rc, 0)
                    printed = " ".join(str(call.args[0]) for call in p.call_args_list)
                    self.assertIn("J1", printed)
                    self.assertIn("J2", printed)


class TestCmdSubmit(unittest.TestCase):
    def test_video_missing(self):
        args = MagicMock(video="/nonexistent/x.mp4", job_id=None, language="id", confirm_source_upload=True, confirm_processing=True, confirm_drive_upload=True)
        self.assertEqual(CLI.cmd_submit(args), 1)

    def test_invalid_job_id(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="bad id!!", language="id", confirm_source_upload=True, confirm_processing=True, confirm_drive_upload=True)
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                self.assertEqual(CLI.cmd_submit(args), 1)

    def test_submit_requires_all_consents_before_any_drive_or_github_action(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="MY-JOB", language="id", confirm_source_upload=False, confirm_processing=False, confirm_drive_upload=False)
            with patch("scripts.autoclip_cli.rclone_upload") as upload:
                with patch("scripts.autoclip_cli.github_trigger_workflow") as trigger:
                    self.assertEqual(CLI.cmd_submit(args), 1)
                    upload.assert_not_called()
                    trigger.assert_not_called()

    def test_parser_exposes_all_three_explicit_consent_flags(self):
        args = CLI.build_parser().parse_args([
            "submit", "video.mp4", "--confirm-source-upload",
            "--confirm-processing", "--confirm-drive-upload",
        ])
        self.assertTrue(args.confirm_source_upload)
        self.assertTrue(args.confirm_processing)
        self.assertTrue(args.confirm_drive_upload)
        self.assertEqual(CLI.DEFAULT_REF, "cloud-agent-integration-staging")

    def test_success_flow(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="MY-JOB", language="id", confirm_source_upload=True, confirm_processing=True, confirm_drive_upload=True)
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                    with patch.object(CLI, "rclone_upload", return_value=(True, "")), \
                         patch.object(CLI, "github_trigger_workflow", return_value=(True, "")) as trigger:
                        rc = CLI.cmd_submit(args)
                        self.assertEqual(rc, 0)
                        job = CLI.get_job("MY-JOB")
                        self.assertEqual(job["status"], "triggered")
                        self.assertEqual(job["video"], "v.mp4")
                        sent_inputs = trigger.call_args.args[-1]
                        self.assertEqual(sent_inputs["confirm_processing"], "true")
                        self.assertEqual(sent_inputs["confirm_drive_upload"], "true")

    def test_upload_fail(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="J1", language="id", confirm_source_upload=True, confirm_processing=True, confirm_drive_upload=True)
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                    with patch.object(CLI, "rclone_upload", return_value=(False, "boom")):
                        rc = CLI.cmd_submit(args)
                        self.assertEqual(rc, 1)


class TestCmdFetch(unittest.TestCase):
    def test_invalid_job_id(self):
        args = MagicMock(job_id="bad/id", output=None)
        self.assertEqual(CLI.cmd_fetch(args), 1)

    def test_success(self):
        with tempfile.TemporaryDirectory() as td:
            args = MagicMock(job_id="J1", output=str(Path(td) / "fetched"))
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                    with patch.object(CLI, "rclone_download", return_value=(True, "")):
                        rc = CLI.cmd_fetch(args)
                        self.assertEqual(rc, 0)
                        job = CLI.get_job("J1")
                        self.assertEqual(job["status"], "fetched")

    def test_download_fail(self):
        with tempfile.TemporaryDirectory() as td:
            args = MagicMock(job_id="J1", output=str(Path(td) / "out"))
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                    with patch.object(CLI, "rclone_download", return_value=(False, "no such")):
                        rc = CLI.cmd_fetch(args)
                        self.assertEqual(rc, 1)


class TestCmdStatus(unittest.TestCase):
    def test_no_runs(self):
        with tempfile.TemporaryDirectory() as td:
            args = MagicMock(job_id=None)
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "github_list_runs", return_value=[]):
                    rc = CLI.cmd_status(args)
                    self.assertEqual(rc, 0)

    def test_with_job_id_local_record(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                CLI.record_job("J1", video="v.mp4", status="triggered", drive_output="gdrive:x")
                args = MagicMock(job_id="J1")
                with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                    with patch.object(CLI, "github_list_runs", return_value=[]):
                        with patch("builtins.print") as p:
                            rc = CLI.cmd_status(args)
                            self.assertEqual(rc, 0)
                            printed = " ".join(str(call.args[0]) for call in p.call_args_list)
                            self.assertIn("J1", printed)
                            self.assertIn("triggered", printed)



class TestYouTubeUrlImportCli(unittest.TestCase):
    def test_url_validation_accepts_supported_https_hosts_only(self):
        for url in [
            "https://www.youtube.com/watch?v=abc123",
            "https://youtu.be/abc123",
            "https://m.youtube.com/watch?v=abc123",
        ]:
            self.assertTrue(CLI._validate_youtube_url(url))
        for url in [
            "http://youtube.com/watch?v=abc123",
            "https://youtube.com.evil.example/watch?v=abc123",
            "https://example.com/watch?v=abc123",
            "https://user:pass@youtube.com/watch?v=abc123",
            "not-a-url",
        ]:
            self.assertFalse(CLI._validate_youtube_url(url))

    def test_import_requires_all_three_consents_before_dispatch(self):
        args = MagicMock(
            video_url="https://youtu.be/abc123",
            import_id="YT-TEST-001",
        )
        with patch.object(CLI, "_confirm_import_action", side_effect=[True, False]) as confirm:
            with patch.object(CLI, "get_config") as get_config:
                with patch.object(CLI, "github_trigger_workflow") as trigger:
                    self.assertEqual(CLI.cmd_import_url(args), 1)
                    self.assertEqual(confirm.call_count, 2)
                    get_config.assert_not_called()
                    trigger.assert_not_called()

    def test_import_success_dispatches_main_launcher_with_separate_confirmations(self):
        args = MagicMock(
            video_url="https://www.youtube.com/watch?v=abc123",
            import_id="YT-TEST-002",
        )
        cfg = {
            "github_token": "token",
            "github_repo": CLI.DEFAULT_REPO,
            "drive_remote": CLI.DRIVE_REMOTE,
        }
        with patch.object(CLI, "_confirm_import_action", return_value=True) as confirm:
            with patch.object(CLI, "get_config", return_value=cfg):
                with patch.object(CLI, "github_trigger_workflow", return_value=(True, "")) as trigger:
                    with patch.object(CLI, "record_job") as record:
                        self.assertEqual(CLI.cmd_import_url(args), 0)
        self.assertEqual(confirm.call_count, 3)
        call = trigger.call_args
        self.assertEqual(call.args[2], "youtube-url-import-launcher.yml")
        self.assertEqual(call.args[3], "main")
        self.assertEqual(call.args[4]["confirm_import"], "true")
        self.assertEqual(call.args[4]["confirm_rights"], "true")
        self.assertEqual(call.args[4]["confirm_drive_upload"], "true")
        record.assert_called_once()
        self.assertFalse(record.call_args.kwargs["pipeline_started"])

    def test_import_refuses_repo_override(self):
        args = MagicMock(
            video_url="https://youtu.be/abc123",
            import_id="YT-TEST-003",
        )
        cfg = {"github_token": "token", "github_repo": "someone/else", "drive_remote": "gdrive"}
        with patch.object(CLI, "_confirm_import_action", return_value=True):
            with patch.object(CLI, "get_config", return_value=cfg):
                with patch.object(CLI, "github_trigger_workflow") as trigger:
                    self.assertEqual(CLI.cmd_import_url(args), 1)
                    trigger.assert_not_called()

    def test_parser_exposes_import_url(self):
        args = CLI.build_parser().parse_args([
            "import-url", "https://youtu.be/abc123", "--import-id", "YT-123",
        ])
        self.assertEqual(args.command, "import-url")
        self.assertEqual(args.import_id, "YT-123")
