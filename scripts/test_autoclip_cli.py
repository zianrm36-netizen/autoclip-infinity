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


class TestBuildParser(unittest.TestCase):
    def test_process_defaults(self):
        args = CLI.build_parser().parse_args(["process", "video.mp4"])
        self.assertEqual(args.max_clips, 5)
        self.assertEqual(args.keep_input, "0")

    def test_max_clips_must_be_positive(self):
        for value in ("0", "-1", "abc"):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit):
                    CLI.build_parser().parse_args(
                        ["process", "video.mp4", "--max-clips", value]
                    )

    def test_keep_input_only_accepts_zero_or_one(self):
        for value in ("2", "-1", "true"):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit):
                    CLI.build_parser().parse_args(
                        ["process", "video.mp4", "--keep-input", value]
                    )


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
    def test_missing_token_exits(self):
        with patch.dict(CLI.os.environ, {}, clear=False):
            CLI.os.environ.pop("GITHUB_TOKEN", None)
            with self.assertRaises(SystemExit) as ctx:
                CLI.get_config()
            self.assertIn("GITHUB_TOKEN", str(ctx.exception))

    def test_with_token_defaults(self):
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_xxx"}, clear=False):
            CLI.os.environ.pop("GITHUB_REPO", None)
            CLI.os.environ.pop("DRIVE_REMOTE", None)
            cfg = CLI.get_config()
            self.assertEqual(cfg["github_token"], "ghp_xxx")
            self.assertEqual(cfg["github_repo"], CLI.DEFAULT_REPO)
            self.assertEqual(cfg["drive_remote"], CLI.DRIVE_REMOTE)

    def test_with_overrides(self):
        with patch.dict(CLI.os.environ, {
            "GITHUB_TOKEN": "ghp_xxx",
            "GITHUB_REPO": "me/myrepo",
            "DRIVE_REMOTE": "drive2:FOO",
        }, clear=False):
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
                ok, err = CLI.rclone_upload(f, "drive:x")
                self.assertTrue(ok)

    def test_upload_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "v.mp4"
            f.write_bytes(b"x")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=1, stderr="rclone failed")
                ok, err = CLI.rclone_upload(f, "drive:x")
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
        for jid in ["", "has space", "semi;colon", "slash/path", "q?mark", "new\nline"]:
            self.assertFalse(CLI._validate_job_id(jid), f"should be invalid: {jid}")

    def test_generated_ids_are_unique_and_valid(self):
        first = CLI._generate_job_id()
        second = CLI._generate_job_id()
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith("AUTO-"))
        self.assertTrue(CLI._validate_job_id(first))
        self.assertTrue(CLI._validate_job_id(second))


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
        args = MagicMock(video="/nonexistent/x.mp4", job_id=None, language="id")
        self.assertEqual(CLI.cmd_submit(args), 1)

    def test_invalid_job_id(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="bad id!!", language="id")
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                self.assertEqual(CLI.cmd_submit(args), 1)

    def test_success_flow(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="MY-JOB", language="id")
            with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
                with patch.object(CLI, "JOBS_FILE", Path(td) / "jobs.json"):
                    with patch.object(CLI, "rclone_upload", return_value=(True, "")), \
                         patch.object(CLI, "github_trigger_workflow", return_value=(True, "")):
                        rc = CLI.cmd_submit(args)
                        self.assertEqual(rc, 0)
                        job = CLI.get_job("MY-JOB")
                        self.assertEqual(job["status"], "triggered")
                        self.assertEqual(job["video"], "v.mp4")

    def test_upload_fail(self):
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "v.mp4"
            v.write_bytes(b"x")
            args = MagicMock(video=str(v), job_id="J1", language="id")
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


# ===== M9.2: process helper tests =====

class TestParseIso(unittest.TestCase):
    def test_z_suffix(self):
        dt = CLI._parse_iso("2026-12-21T00:00:00Z")
        self.assertEqual(dt.year, 2026)
        self.assertEqual(dt.month, 12)
        self.assertEqual(dt.day, 21)

    def test_offset_suffix(self):
        dt = CLI._parse_iso("2026-12-21T00:00:00+00:00")
        self.assertEqual(dt.year, 2026)


class TestDetectInput(unittest.TestCase):
    def test_http_url(self):
        t, v = CLI._detect_input("http://youtube.com/watch?v=x")
        self.assertEqual(t, "url")
        self.assertEqual(v, "http://youtube.com/watch?v=x")

    def test_https_url(self):
        t, v = CLI._detect_input("https://tiktok.com/@user/video/123")
        self.assertEqual(t, "url")

    def test_local_file(self):
        t, v = CLI._detect_input("/some/path/video.mp4")
        self.assertEqual(t, "file")
        self.assertTrue(v.endswith("video.mp4"))

    def test_relative_path(self):
        t, v = CLI._detect_input("video.mp4")
        self.assertEqual(t, "file")
        self.assertTrue(v.startswith("/"))


class TestTriggerAndWait(unittest.TestCase):
    def test_trigger_fail_403(self):
        with patch("scripts.autoclip_cli.requests.post") as post:
            post.return_value = MagicMock(status_code=403, text="Forbidden")
            run, err = CLI._trigger_and_wait_workflow("t", "o/r", "w.yml", {"a": "b"})
            self.assertIsNone(run)
            self.assertIn("403", err)

    def test_trigger_network_error(self):
        import requests as _r
        with patch("scripts.autoclip_cli.requests.post") as post:
            post.side_effect = _r.ConnectionError("dns")
            run, err = CLI._trigger_and_wait_workflow("t", "o/r", "w.yml", {})
            self.assertIsNone(run)
            self.assertIn("network error", err)

    def test_accepts_run_timestamp_two_seconds_before_trigger(self):
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz

        trig_resp = MagicMock(status_code=204, text="")
        runs_resp = MagicMock(status_code=200, json=lambda: {
            "workflow_runs": [{
                "id": 998,
                "created_at": "2026-12-21T00:00:00Z",
                "event": "workflow_dispatch",
                "head_branch": CLI._active_ref(),
                "display_title": "AUTOCLIP-TIMESTAMP-001-analyze",
            }]
        })
        run_resp = MagicMock(status_code=200, json=lambda: {
            "id": 998,
            "status": "completed",
            "conclusion": "success",
        })

        delayed_timestamp = lambda _: _dt.now(_tz.utc) - _td(seconds=2)

        with (
            patch("scripts.autoclip_cli.requests.post", return_value=trig_resp),
            patch("scripts.autoclip_cli.requests.get", side_effect=[runs_resp, run_resp]),
            patch("autoclip_cli._parse_iso", side_effect=delayed_timestamp),
            patch("scripts.autoclip_cli.time.sleep"),
        ):
            run, err = CLI._trigger_and_wait_workflow(
                "t", "o/r", "w.yml",
                {"job_id": "TIMESTAMP-001", "mode": "analyze"},
                max_wait_s=10, poll_s=0.1,
            )

        self.assertIsNotNone(run)
        self.assertEqual(run["conclusion"], "success")
        self.assertEqual(err, "")

    def test_trigger_success_then_run_found_and_completed(self):
        import requests as _r
        from datetime import datetime as _dt, timezone as _tz

        # Trigger OK
        trig_resp = MagicMock(status_code=204, text="")

        # Runs list includes new run - use future timestamp to beat trigger_ts
        run_created = "2099-12-31T23:59:59Z"
        runs_resp = MagicMock(status_code=200, json=lambda: {
            "workflow_runs": [{"id": 999, "created_at": run_created, "event": "workflow_dispatch", "head_branch": CLI._active_ref(), "display_title": "AUTOCLIP-PIPELINE-001-analyze"}]
        })

        # Individual run completed
        run_resp = MagicMock(status_code=200, json=lambda: {
            "id": 999, "status": "completed", "conclusion": "success"
        })

        with patch("scripts.autoclip_cli.requests.post", return_value=trig_resp), \
             patch("scripts.autoclip_cli.requests.get", side_effect=[runs_resp, run_resp]), \
             patch("scripts.autoclip_cli.time.sleep"):
            run, err = CLI._trigger_and_wait_workflow("t", "o/r", "w.yml", {"job_id": "PIPELINE-001", "mode": "analyze"}, max_wait_s=10, poll_s=0.1)
            self.assertIsNotNone(run)
            self.assertEqual(run["conclusion"], "success")
            self.assertEqual(err, "")


class TestRcloneSingleHelpers(unittest.TestCase):
    def test_download_success(self):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "x.json"
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = CLI._rclone_download_single("drive:x", dst)
                self.assertTrue(ok)
                self.assertTrue(dst.parent.exists())

    def test_download_fail(self):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "x.json"
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=1, stderr="rclone died")
                ok, err = CLI._rclone_download_single("drive:x", dst)
                self.assertFalse(ok)
                self.assertIn("rclone died", err)

    def test_upload_missing_local(self):
        ok, err = CLI._rclone_upload_single(Path("/nonexistent/x"), "drive:x")
        self.assertFalse(ok)
        self.assertIn("not found", err)

    def test_upload_success(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "x.json"
            src.write_text("{}")
            with patch("scripts.autoclip_cli.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stderr="")
                ok, err = CLI._rclone_upload_single(src, "drive:x")
                self.assertTrue(ok)


# ===== M9.3: edit list + menu tests =====

class TestBuildEditList(unittest.TestCase):
    def test_verified_only(self):
        data = {
            "verified_candidates": [
                {"category": "HOOK", "start_seconds": 10, "end_seconds": 12, "evidence": "t1"},
            ],
            "rejected_candidates": [],
        }
        result = CLI._build_edit_list(data)
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["keep"])
        self.assertTrue(result[0]["was_verified"])

    def test_mixed_sorted(self):
        data = {
            "verified_candidates": [
                {"category": "HOOK", "start_seconds": 10, "end_seconds": 12, "evidence": "t1"},
                {"category": "PAYOFF", "start_seconds": 20, "end_seconds": 22, "evidence": "t2"},
            ],
            "rejected_candidates": [
                {"candidate": {"category": "CTA", "start_seconds": 5, "end_seconds": 7, "evidence": "t3"},
                 "ai_confidence": 3, "ai_reason": "low"},
            ],
        }
        result = CLI._build_edit_list(data)
        self.assertEqual(len(result), 3)
        self.assertEqual([c["start_seconds"] for c in result], [5, 10, 20])
        self.assertFalse(result[0]["keep"])
        self.assertTrue(result[1]["keep"])
        self.assertTrue(result[2]["keep"])

    def test_empty(self):
        result = CLI._build_edit_list({"verified_candidates": [], "rejected_candidates": []})
        self.assertEqual(result, [])


class TestRunEditMenu(unittest.TestCase):
    def _sample(self):
        return {
            "verified_candidates": [
                {"category": "HOOK", "start_seconds": 10, "end_seconds": 12, "evidence": "hello"},
                {"category": "PAYOFF", "start_seconds": 20, "end_seconds": 22, "evidence": "world"},
            ],
            "rejected_candidates": [],
            "ai_verified": True,
            "candidates_after": 2,
        }

    def test_cancel(self):
        with patch("builtins.input", side_effect=["cancel"]):
            self.assertIsNone(CLI._run_edit_menu(self._sample()))

    def test_save_no_changes(self):
        with patch("builtins.input", side_effect=["save"]):
            result = CLI._run_edit_menu(self._sample())
        self.assertIsNotNone(result)
        self.assertTrue(result.get("edited"))
        self.assertEqual(len(result["verified_candidates"]), 2)

    def test_toggle_then_save(self):
        with patch("builtins.input", side_effect=["toggle 1", "save"]):
            result = CLI._run_edit_menu(self._sample())
        self.assertEqual(len(result["verified_candidates"]), 1)
        self.assertEqual(result["verified_candidates"][0]["category"], "PAYOFF")

    def test_rejected_history_preserved(self):
        data = self._sample()
        data["rejected_candidates"] = [{
            "candidate": {
                "category": "REVEAL",
                "start_seconds": 30,
                "end_seconds": 35,
                "evidence": "old rejection",
            },
            "ai_confidence": 0.25,
            "ai_reason": "low confidence",
        }]
        with patch("builtins.input", side_effect=["toggle 1", "save"]):
            result = CLI._run_edit_menu(data)

        self.assertEqual(len(result["rejected_candidates"]), 2)
        self.assertTrue(any(
            r["candidate"]["evidence"] == "old rejection"
            for r in result["rejected_candidates"]
        ))
        rebuilt = CLI._build_edit_list(result)
        self.assertTrue(any(
            c["evidence"] == "old rejection" and not c["keep"]
            for c in rebuilt
        ))

    def test_add_then_save(self):
        with patch("builtins.input", side_effect=["add 50 55 REVEAL new manual", "save"]):
            result = CLI._run_edit_menu(self._sample())
        self.assertEqual(len(result["verified_candidates"]), 3)
        cats = [c["category"] for c in result["verified_candidates"]]
        self.assertIn("REVEAL", cats)

    def test_remove_then_save(self):
        with patch("builtins.input", side_effect=["remove 1", "save"]):
            result = CLI._run_edit_menu(self._sample())
        self.assertEqual(len(result["verified_candidates"]), 1)

    def test_edit_then_save(self):
        with patch("builtins.input", side_effect=["edit 1", "15", "18", "HOOK", "edited text", "save"]):
            result = CLI._run_edit_menu(self._sample())
        starts = [c["start_seconds"] for c in result["verified_candidates"]]
        self.assertIn(15.0, starts)


class TestCmdProcess(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.td_path = Path(self.td.name)
        self._patches = [
            patch.object(Path, "home", return_value=self.td_path),
            patch.object(CLI, "WORK_DIR", self.td_path / ".autoclip_work"),
            patch.object(CLI, "JOBS_FILE", self.td_path / "jobs.json"),
            patch.object(CLI, "_check_drive_job_exists", return_value=(False, "")),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.td.cleanup()

    def _make_args(self, input_str, job_id="TEST-JOB", no_edit=False):
        return MagicMock(input=input_str, job_id=job_id, language="id",
                         max_clips=5, no_edit=no_edit, keep_input="0")

    def _seed_verified(self, job_id, n=2):
        p = self.td_path / ".autoclip_work" / job_id / "verified_candidates.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "verified_candidates": [
                {"category": "HOOK", "start_seconds": float(i * 5 + 10),
                 "end_seconds": float(i * 5 + 12), "evidence": f"e{i}"}
                for i in range(n)
            ],
            "rejected_candidates": [], "candidates_before": n,
            "candidates_after": n, "ai_verified": True,
        }))

    def _ok_run(self, rid=100):
        return {"id": rid, "conclusion": "success", "status": "completed"}

    def test_invalid_job_id(self):
        args = self._make_args("/tmp/x.mp4", job_id="bad id!")
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            self.assertEqual(CLI.cmd_process(args), 1)

    def test_local_duplicate_rejected_before_upload_or_trigger(self):
        video = self.td_path / "duplicate.mp4"
        video.write_bytes(b"data")
        CLI.record_job("DUP-001", status="completed")
        args = self._make_args(str(video), job_id="DUP-001")
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "rclone_upload") as upload:
                with patch.object(CLI, "_trigger_and_wait_workflow") as trigger:
                    self.assertEqual(CLI.cmd_process(args), 1)
        upload.assert_not_called()
        trigger.assert_not_called()

    def test_drive_check_error_rejected_before_upload_or_trigger(self):
        video = self.td_path / "drive-error.mp4"
        video.write_bytes(b"data")
        args = self._make_args(str(video), job_id="DRIVE-ERR")
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_check_drive_job_exists", return_value=(None, "simulated Drive failure")):
                with patch.object(CLI, "rclone_upload") as upload:
                    with patch.object(CLI, "_trigger_and_wait_workflow") as trigger:
                        self.assertEqual(CLI.cmd_process(args), 1)
        upload.assert_not_called()
        trigger.assert_not_called()

    def test_corrupt_job_history_rejected_before_upload_or_trigger(self):
        video = self.td_path / "corrupt-history.mp4"
        video.write_bytes(b"data")
        CLI.JOBS_FILE.write_text("{invalid json")
        args = self._make_args(str(video), job_id="CORRUPT-001")
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "rclone_upload") as upload:
                with patch.object(CLI, "_trigger_and_wait_workflow") as trigger:
                    self.assertEqual(CLI.cmd_process(args), 1)
        upload.assert_not_called()
        trigger.assert_not_called()

    def test_missing_file(self):
        args = self._make_args(str(self.td_path / "missing.mp4"))
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            self.assertEqual(CLI.cmd_process(args), 1)
        self.assertIsNone(CLI.get_job(args.job_id))

    def test_url_happy_no_edit(self):
        args = self._make_args("https://youtube.com/watch?v=x", job_id="URL-001", no_edit=True)
        self._seed_verified("URL-001", n=2)
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_trigger_and_wait_workflow", return_value=(self._ok_run(), "")):
                with patch.object(CLI, "_rclone_download_single", return_value=(True, "")):
                    with patch.object(CLI, "rclone_download", return_value=(True, "")):
                        self.assertEqual(CLI.cmd_process(args), 0)

    def test_file_happy_no_edit(self):
        v = self.td_path / "vid.mp4"
        v.write_bytes(b"data")
        args = self._make_args(str(v), job_id="FILE-001", no_edit=True)
        self._seed_verified("FILE-001", n=1)
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "rclone_upload", return_value=(True, "")):
                with patch.object(CLI, "_trigger_and_wait_workflow", return_value=(self._ok_run(), "")):
                    with patch.object(CLI, "_rclone_download_single", return_value=(True, "")):
                        with patch.object(CLI, "rclone_download", return_value=(True, "")):
                            self.assertEqual(CLI.cmd_process(args), 0)

    def test_analyze_failed(self):
        args = self._make_args("https://youtube.com/watch?v=x", job_id="AN-FAIL", no_edit=True)
        self._seed_verified("AN-FAIL", n=1)
        failed = {"id": 100, "conclusion": "failure", "status": "completed", "html_url": "https://x"}
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_trigger_and_wait_workflow", return_value=(failed, "")):
                self.assertEqual(CLI.cmd_process(args), 1)

    def test_edit_cancelled(self):
        args = self._make_args("https://youtube.com/watch?v=x", job_id="CANCEL-001", no_edit=False)
        self._seed_verified("CANCEL-001", n=1)
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_trigger_and_wait_workflow", return_value=(self._ok_run(), "")):
                with patch.object(CLI, "_rclone_download_single", return_value=(True, "")):
                    with patch.object(CLI, "_run_edit_menu", return_value=None):
                        self.assertEqual(CLI.cmd_process(args), 0)

    def test_final_download_failed_records_fetch_failed(self):
        args = self._make_args(
            "https://youtube.com/watch?v=x",
            job_id="FETCH-FAIL",
            no_edit=True,
        )
        self._seed_verified("FETCH-FAIL", n=1)
        side = [(self._ok_run(100), ""), (self._ok_run(101), "")]

        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_trigger_and_wait_workflow", side_effect=side):
                with patch.object(CLI, "_rclone_download_single", return_value=(True, "")):
                    with patch.object(CLI, "rclone_download", return_value=(False, "simulated download failure")):
                        self.assertEqual(CLI.cmd_process(args), 1)

        job = CLI.get_job("FETCH-FAIL")
        self.assertEqual(job["status"], "fetch_failed")
        self.assertEqual(job["error"], "simulated download failure")

    def test_render_failed(self):
        args = self._make_args("https://youtube.com/watch?v=x", job_id="RD-FAIL", no_edit=True)
        self._seed_verified("RD-FAIL", n=1)
        failed = {"id": 101, "conclusion": "failure", "status": "completed", "html_url": "https://x"}
        side = [(self._ok_run(100), ""), (failed, "")]
        with patch.dict(CLI.os.environ, {"GITHUB_TOKEN": "ghp_x"}, clear=False):
            with patch.object(CLI, "_trigger_and_wait_workflow", side_effect=side):
                with patch.object(CLI, "_rclone_download_single", return_value=(True, "")):
                    self.assertEqual(CLI.cmd_process(args), 1)


class TestMainErrorHandling(unittest.TestCase):
    def test_main_handles_oserror(self):
        from argparse import Namespace
        args = Namespace(func=MagicMock(side_effect=OSError("simulated disk failure")))

        with patch.object(CLI, "load_env_file"):
            with patch.object(CLI, "build_parser") as parser:
                parser.return_value.parse_args.return_value = args
                with patch("builtins.print") as mock_print:
                    self.assertEqual(CLI.main([]), 1)

        self.assertTrue(any(
            "file operation failed" in str(call)
            for call in mock_print.call_args_list
        ))
