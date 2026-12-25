import configparser
import json
import unittest
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import patch

from scripts.configure_rclone_from_secrets import (
    AUTOCLIP_ROOT_FOLDER_ID,
    build_config,
    exchange_refresh_token,
)


class _FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class BuildRcloneConfigTests(unittest.TestCase):
    def test_builds_locked_gdrive_remote_with_real_oauth_token(self):
        token = {
            "access_token": "short-lived-access",
            "token_type": "Bearer",
            "refresh_token": "long-lived-refresh",
            "expiry": "2027-01-01T00:00:00Z",
        }
        content = build_config("long-lived-refresh", "client-id", "client-secret", token)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(content)
        remote = parser["gdrive"]

        self.assertEqual(remote["type"], "drive")
        self.assertEqual(remote["client_id"], "client-id")
        self.assertEqual(remote["client_secret"], "client-secret")
        self.assertEqual(remote["scope"], "drive")
        self.assertEqual(remote["root_folder_id"], AUTOCLIP_ROOT_FOLDER_ID)
        self.assertEqual(json.loads(remote["token"]), token)
        self.assertNotIn("EXPIRED_TEST_TOKEN", content)
        self.assertNotIn("2000-01-01", content)

    @patch("scripts.configure_rclone_from_secrets.urlopen")
    def test_refresh_exchange_returns_real_access_token_and_preserves_refresh_token(self, mocked_urlopen):
        mocked_urlopen.return_value = _FakeResponse(
            {"access_token": "fresh-access", "token_type": "Bearer", "expires_in": 3600}
        )
        token = exchange_refresh_token("long-lived-refresh", "client-id", "client-secret")

        self.assertEqual(token["access_token"], "fresh-access")
        self.assertEqual(token["refresh_token"], "long-lived-refresh")
        self.assertEqual(token["token_type"], "Bearer")
        expiry = datetime.fromisoformat(str(token["expiry"]).replace("Z", "+00:00"))
        self.assertGreater(expiry, datetime.now(timezone.utc))
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://oauth2.googleapis.com/token")
        self.assertIn(b"grant_type=refresh_token", request.data)
        self.assertIn(b"refresh_token=long-lived-refresh", request.data)

    def test_rejects_missing_secret_without_echoing_values(self):
        with self.assertRaisesRegex(ValueError, "RCLONE_CONFIG_SECRET"):
            exchange_refresh_token("refresh-value", "client-id", "")

    @patch("scripts.configure_rclone_from_secrets.urlopen")
    def test_rejects_invalid_refresh_response(self, mocked_urlopen):
        mocked_urlopen.return_value = _FakeResponse({"token_type": "Bearer"})
        with self.assertRaisesRegex(RuntimeError, "missing a valid access token"):
            exchange_refresh_token("refresh-value", "client-id", "client-secret")

    def test_rejects_incomplete_token_config(self):
        with self.assertRaisesRegex(ValueError, "complete Google OAuth token"):
            build_config("refresh-value", "client-id", "client-secret", {})


if __name__ == "__main__":
    unittest.main()
