"""Regression tests for the dedicated AUTOCLIP_INFINITY Drive-root guard."""
import configparser
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import verify_drive_root


class VerifyDriveRootTests(unittest.TestCase):
    def _config(self, path: Path, *, remote_type="drive", root_id="dedicated-root"):
        parser = configparser.ConfigParser()
        parser["gdrive"] = {
            "type": remote_type,
            "root_folder_id": root_id,
            "client_id": "test-only",
        }
        with path.open("w", encoding="utf-8") as handle:
            parser.write(handle)

    def test_accepts_only_the_expected_dedicated_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "rclone.conf"
            self._config(config)
            with patch.object(verify_drive_root, "CONFIG_PATH", config), patch.object(
                verify_drive_root, "EXPECTED_ROOT_ID", "dedicated-root"
            ):
                self.assertEqual(verify_drive_root.main(), 0)

    def test_rejects_a_different_drive_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "rclone.conf"
            self._config(config, root_id="personal-drive-root")
            with patch.object(verify_drive_root, "CONFIG_PATH", config), patch.object(
                verify_drive_root, "EXPECTED_ROOT_ID", "dedicated-root"
            ):
                self.assertEqual(verify_drive_root.main(), 2)

    def test_rejects_non_google_drive_remote(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "rclone.conf"
            self._config(config, remote_type="dropbox")
            with patch.object(verify_drive_root, "CONFIG_PATH", config), patch.object(
                verify_drive_root, "EXPECTED_ROOT_ID", "dedicated-root"
            ):
                self.assertEqual(verify_drive_root.main(), 2)

    def test_environment_cannot_override_the_approved_root(self):
        with patch.dict(os.environ, {"AUTOCLIP_DRIVE_ROOT_FOLDER_ID": "personal-drive-root"}):
            self.assertEqual(
                verify_drive_root.EXPECTED_ROOT_ID,
                "1kpLTiZm7e60aoBs-sFRKKup6WKjcwsz8",
            )

    def test_rejects_missing_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "missing.conf"
            with patch.object(verify_drive_root, "CONFIG_PATH", config):
                self.assertEqual(verify_drive_root.main(), 2)


if __name__ == "__main__":
    unittest.main()
