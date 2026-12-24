import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts.autoclip_adapter.providers import (
    BridgeAccessJobReader,
    GoogleDriveReader,
    GoogleOAuthTokenProvider,
    ProviderError,
    build_runtime,
    RuntimeConfig,
    _NoRedirect,
)


class FakeTokens:
    def __init__(self):
        self.invalidations = 0

    def get_token(self):
        return "test-access-token"

    def invalidate(self):
        self.invalidations += 1


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.tokens = FakeTokens()
        self.drive = GoogleDriveReader(self.tokens, "input-root", "output-root")

    def test_input_listing_is_pinned_to_configured_input_root(self):
        payload = {"files": [{
            "id": "file-1", "name": "video.mp4", "mimeType": "video/mp4",
            "size": "42", "parents": ["input-root"],
        }]}
        with patch("scripts.autoclip_adapter.providers._read_response", return_value=json.dumps(payload).encode()) as read:
            result = self.drive.list_direct_children("input-root", page_size=100)
        request = read.call_args.args[0]
        query = parse_qs(urlsplit(request.full_url).query)["q"][0]
        self.assertIn("'input-root' in parents", query)
        self.assertIn("trashed = false", query)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-access-token")
        self.assertEqual(result["items"][0]["id"], "file-1")
        self.assertEqual(result["items"][0]["size_bytes"], 42)

    def test_drive_reader_rejects_any_unconfigured_parent(self):
        with self.assertRaises(ProviderError) as caught:
            self.drive.list_direct_children("some-other-drive-folder", page_size=100)
        self.assertEqual(caught.exception.code, "drive_parent_out_of_scope")

    def test_artifacts_resolve_exact_job_pipeline_and_clips_children(self):
        responses = [
            {"files": [{"id": "job-folder", "name": "job-1", "mimeType": "application/vnd.google-apps.folder", "parents": ["output-root"]}]},
            {"files": [{"id": "pipeline-folder", "name": "PIPELINE", "mimeType": "application/vnd.google-apps.folder", "parents": ["job-folder"]}]},
            {"files": [
                {"id": "clips-folder", "name": "clips", "mimeType": "application/vnd.google-apps.folder", "parents": ["pipeline-folder"]},
                {"id": "report", "name": "pipeline_report.json", "mimeType": "application/json", "size": "200", "parents": ["pipeline-folder"]},
                {"id": "other-folder", "name": "other", "mimeType": "application/vnd.google-apps.folder", "parents": ["pipeline-folder"]},
                {"id": "spoofed-file", "name": "spoofed.mp4", "mimeType": "video/mp4", "size": "1", "parents": ["wrong-parent"]},
            ]},
            {"files": [{"id": "clip-1", "name": "clip_01.mp4", "mimeType": "video/mp4", "size": "1000", "parents": ["clips-folder"]},
                {"id": "spoofed-clip", "name": "spoofed.mp4", "mimeType": "video/mp4", "size": "1", "parents": ["wrong-folder"]}]},
        ]
        with patch("scripts.autoclip_adapter.providers._read_response", side_effect=[json.dumps(x).encode() for x in responses]) as read:
            artifacts = self.drive.list_job_artifacts("job-1")
        self.assertEqual([x["id"] for x in artifacts], ["clip-1", "report"])
        self.assertTrue(all(x["parent_job_id"] == "job-1" for x in artifacts))
        self.assertTrue(all(x["output_root_id"] == "output-root" for x in artifacts))
        self.assertEqual(read.call_count, 4)

    def test_report_is_read_from_exact_pipeline_report_file(self):
        responses = [
            {"files": [{"id": "job-folder", "name": "job-1", "mimeType": "application/vnd.google-apps.folder", "parents": ["output-root"]}]},
            {"files": [{"id": "pipeline-folder", "name": "PIPELINE", "mimeType": "application/vnd.google-apps.folder", "parents": ["job-folder"]}]},
            {"files": [{"id": "report-file-id", "name": "pipeline_report.json", "mimeType": "application/json", "parents": ["pipeline-folder"]}]},
        ]
        raw = {"job_id": "job-1", "status": "completed", "api_token": "private"}
        with patch("scripts.autoclip_adapter.providers._read_response", side_effect=[
            *[json.dumps(x).encode() for x in responses], json.dumps(raw).encode()
        ]) as read:
            report = self.drive.get_job_report("job-1")
        self.assertEqual(report["job_id"], "job-1")
        self.assertEqual(report["api_token"], "private")  # redaction occurs at adapter boundary
        request = read.call_args.args[0]
        self.assertIn("/files/report-file-id", request.full_url)
        self.assertIn("alt=media", request.full_url)

    def test_bridge_lookup_uses_fixed_path_and_cloudflare_service_headers(self):
        payload = {"ok": True, "job_id": "job-1", "task": {"status": "queued"}}
        bridge = BridgeAccessJobReader("https://bridge.example.com", "client-id", "client-secret")
        bridge.bind_allowed_user("operator-1")
        with patch("scripts.autoclip_adapter.providers._read_response", return_value=json.dumps(payload).encode()) as read:
            task = bridge.get_task_by_job_id("job-1")
        request = read.call_args.args[0]
        self.assertEqual(request.full_url, "https://bridge.example.com/v1/dashboard/jobs/job-1")
        self.assertEqual(request.get_header("Cf-access-client-id"), "client-id")
        self.assertEqual(request.get_header("Cf-access-client-secret"), "client-secret")
        self.assertEqual(task["status"], "queued")
        self.assertTrue(bridge.user_can_access_job("operator-1", "job-1"))
        self.assertFalse(bridge.user_can_access_job("other-user", "job-1"))

    def test_bridge_base_url_must_be_https(self):
        with self.assertRaises(ValueError):
            BridgeAccessJobReader("http://bridge.example.com", "id", "secret")

    def test_oauth_refresh_token_configuration_is_required(self):
        with self.assertRaises(ValueError):
            GoogleOAuthTokenProvider("", "secret", "refresh")

    def test_runtime_config_requires_every_private_setting(self):
        names = [
            "AUTOCLIP_DRIVE_INPUT_FOLDER_ID", "AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID",
            "AUTOCLIP_ALLOWED_USER_ID", "AUTOCLIP_REQUEST_USER_ID", "AUTOCLIP_BRIDGE_BASE_URL",
            "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
            "GOOGLE_OAUTH_REFRESH_TOKEN", "CF_ACCESS_CLIENT_ID", "CF_ACCESS_CLIENT_SECRET",
        ]
        old = {name: os.environ.pop(name, None) for name in names}
        try:
            with self.assertRaises(ValueError):
                RuntimeConfig.from_env()
        finally:
            for name, value in old.items():
                if value is not None:
                    os.environ[name] = value

    def test_runtime_binds_dynamic_request_user_to_one_allowed_operator(self):
        values = {
            "AUTOCLIP_DRIVE_INPUT_FOLDER_ID": "input-root",
            "AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID": "output-root",
            "AUTOCLIP_ALLOWED_USER_ID": "owner-user",
            "AUTOCLIP_REQUEST_USER_ID": "different-user",
            "AUTOCLIP_BRIDGE_BASE_URL": "https://bridge.example.com",
            "GOOGLE_OAUTH_CLIENT_ID": "client-id",
            "GOOGLE_OAUTH_CLIENT_SECRET": "client-secret",
            "GOOGLE_OAUTH_REFRESH_TOKEN": "refresh-token",
            "CF_ACCESS_CLIENT_ID": "access-id",
            "CF_ACCESS_CLIENT_SECRET": "access-secret",
        }
        old = {name: os.environ.get(name) for name in values}
        try:
            os.environ.update(values)
            config = RuntimeConfig.from_env()
            drive, jobs, request_user_id = build_runtime(config)
            self.assertEqual(request_user_id, "different-user")
            self.assertFalse(jobs.user_can_access_job(request_user_id, "job-1"))
            self.assertTrue(jobs.user_can_access_job("owner-user", "job-1"))
            self.assertEqual(drive.input_folder_id, "input-root")
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_bridge_404_is_mapped_to_missing_job(self):
        bridge = BridgeAccessJobReader("https://bridge.example.com", "id", "secret")
        with patch("scripts.autoclip_adapter.providers._read_response", side_effect=ProviderError("provider_not_found")):
            self.assertIsNone(bridge.get_task_by_job_id("job-missing"))

    def test_redirects_are_never_followed_by_provider_http_client(self):
        handler = _NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://attacker.invalid/"))

if __name__ == "__main__":
    unittest.main()
