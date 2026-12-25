import configparser
import json
import unittest

from scripts.configure_rclone_from_secrets import (
    AUTOCLIP_ROOT_FOLDER_ID,
    build_config,
)


class BuildRcloneConfigTests(unittest.TestCase):
    def test_builds_gdrive_remote_from_split_secrets(self):
        content = build_config("refresh-value", "client-id", "client-secret")
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(content)
        remote = parser["gdrive"]

        self.assertEqual(remote["type"], "drive")
        self.assertEqual(remote["client_id"], "client-id")
        self.assertEqual(remote["client_secret"], "client-secret")
        self.assertEqual(remote["scope"], "drive")
        self.assertEqual(remote["root_folder_id"], AUTOCLIP_ROOT_FOLDER_ID)

        token = json.loads(remote["token"])
        self.assertEqual(token["refresh_token"], "refresh-value")
        self.assertEqual(token["access_token"], "")
        self.assertEqual(token["token_type"], "Bearer")
        self.assertEqual(token["expiry"], "2000-01-01T00:00:00Z")

    def test_rejects_missing_secret_without_echoing_values(self):
        with self.assertRaisesRegex(ValueError, "RCLONE_CONFIG_SECRET"):
            build_config("refresh-value", "client-id", "")

    def test_rejects_all_missing_secrets(self):
        with self.assertRaises(ValueError):
            build_config("", "", "")


if __name__ == "__main__":
    unittest.main()
