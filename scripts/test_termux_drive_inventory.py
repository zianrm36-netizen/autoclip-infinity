#!/usr/bin/env python3
"""Tests for the read-only Termux Drive inventory display."""
from __future__ import annotations

import unittest

from scripts.termux.projects.autoclip.main import format_drive_folder, format_drive_inventory


class DriveInventoryFormatTests(unittest.TestCase):
    def test_formats_input_and_output_file_lists(self):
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
        self.assertIn("OUTPUT — 1 file", rendered)
        self.assertIn("clips/clip-01.mp4", rendered)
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
        self.assertIn("OUTPUT — 0 file", rendered)
        self.assertIn("Folder kosong.", rendered)

    def test_rejects_unknown_schema(self):
        self.assertIn("tidak dikenali", format_drive_inventory({"schema_version": 2}))

    def test_rejects_missing_folders(self):
        self.assertIn("tidak lengkap", format_drive_inventory({"schema_version": 1}))

    def test_renders_cached_input_and_output_separately(self):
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
        self.assertIn("clip.mp4", output_view)
        self.assertNotIn("source.mp4", output_view)

    def test_folder_view_requires_a_valid_inventory(self):
        self.assertIn("Belum ada inventaris", format_drive_folder(None, "INPUT"))
        self.assertIn("tidak dikenal", format_drive_folder({}, "UNKNOWN"))


if __name__ == "__main__":
    unittest.main()
