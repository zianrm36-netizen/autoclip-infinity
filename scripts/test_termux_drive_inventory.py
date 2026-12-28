#!/usr/bin/env python3
"""Tests for the read-only Termux Drive inventory display."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts.termux.projects.autoclip import main as panel

from scripts.termux.projects.autoclip.main import format_drive_folder, format_drive_inventory


class DriveInventoryRefreshTests(unittest.TestCase):
    def test_refresh_polls_after_input_inventory_request_message(self):
        with patch.object(panel, "start_drive_inventory", return_value=(
            "Permintaan inventaris INPUT dikirim. Kunci publik perangkat tersinkron."
        )), patch.object(
            panel, "check_drive_inventory", return_value="GOOGLE DRIVE: TERHUBUNG"
        ) as check, patch.object(panel.time, "sleep"), patch.object(
            panel.time, "monotonic", side_effect=[0.0, 1.0]
        ):
            result = panel.refresh_drive_inventory()
        self.assertEqual(result, "GOOGLE DRIVE: TERHUBUNG")
        check.assert_called_once()


class DriveInventoryFormatTests(unittest.TestCase):
    def test_formats_only_input_and_omits_output_inventory(self):
        data = {
            "schema_version": 1,
            "drive_root": "AUTOCLIP_INFINITY",
            "checked_at": "2026-12-26T12:00:00+00:00",
            "folders": {
                "INPUT": {"files": [
                    {"path": "source/video.mp4", "size_bytes": 1048576},
                ]},
                "OUTPUT": {"files": [
                    {"path": "clips/clip-01.mp4", "size_bytes": 512},
                ]},
            },
        }
        rendered = format_drive_inventory(data)
        self.assertIn("GOOGLE DRIVE: TERHUBUNG", rendered)
        self.assertIn("INPUT — 1 file", rendered)
        self.assertIn("source/video.mp4", rendered)
        self.assertNotIn("OUTPUT — 1 file", rendered)
        self.assertNotIn("clips/clip-01.mp4", rendered)
        self.assertIn("1.0 MB", rendered)

    def test_empty_folders_are_not_reported_as_connection_failure(self):
        data = {
            "schema_version": 1,
            "folders": {
                "INPUT": {"files": []},
                "OUTPUT": {"files": []},
            },
        }
        rendered = format_drive_inventory(data)
        self.assertIn("INPUT — 0 file", rendered)
        self.assertNotIn("OUTPUT — 0 file", rendered)
        self.assertIn("Folder kosong.", rendered)

    def test_rejects_unknown_schema(self):
        self.assertIn("tidak dikenali", format_drive_inventory({"schema_version": 2}))

    def test_rejects_missing_folders(self):
        self.assertIn("tidak lengkap", format_drive_inventory({"schema_version": 1}))

    def test_output_folder_is_not_exposed(self):
        data = {
            "schema_version": 1,
            "checked_at": "2026-12-26T12:00:00+00:00",
            "folders": {
                "INPUT": {"files": [{"path": "source.mp4", "size_bytes": 1024}]},
                "OUTPUT": {"files": [{"path": "clip.mp4", "size_bytes": 2048}]},
            },
        }
        input_view = format_drive_folder(data, "INPUT")
        output_view = format_drive_folder(data, "OUTPUT")
        self.assertIn("source.mp4", input_view)
        self.assertNotIn("clip.mp4", input_view)
        self.assertIn("OUTPUT tidak diakses", output_view)
        self.assertNotIn("clip.mp4", output_view)
        self.assertNotIn("source.mp4", output_view)

    def test_folder_view_requires_a_valid_inventory(self):
        self.assertIn("Belum ada inventaris", format_drive_folder(None, "INPUT"))
        self.assertIn("tidak dikenal", format_drive_folder({}, "UNKNOWN"))


if __name__ == "__main__":
    unittest.main()
