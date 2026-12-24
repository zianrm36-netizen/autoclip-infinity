"""Fail closed unless rclone gdrive is rooted at the dedicated AUTOCLIP folder."""
from __future__ import annotations

import configparser
from pathlib import Path
import sys

# Deliberately immutable: environment variables must not widen Drive scope.
EXPECTED_ROOT_ID = "1kpLTiZm7e60aoBs-sFRKKup6WKjcwsz8"
CONFIG_PATH = Path.home() / ".config" / "rclone" / "rclone.conf"


def main() -> int:
    parser = configparser.ConfigParser(interpolation=None)
    if not CONFIG_PATH.is_file():
        print("DRIVE_CONFIG_MISSING: refusing Drive access.", file=sys.stderr)
        return 2
    try:
        parser.read(CONFIG_PATH, encoding="utf-8")
        remote = parser["gdrive"]
    except (configparser.Error, KeyError, OSError):
        print("DRIVE_CONFIG_INVALID: refusing Drive access.", file=sys.stderr)
        return 2

    if remote.get("type") != "drive":
        print("DRIVE_REMOTE_TYPE_MISMATCH: refusing Drive access.", file=sys.stderr)
        return 2
    if remote.get("root_folder_id") != EXPECTED_ROOT_ID:
        print("DRIVE_ROOT_FOLDER_MISMATCH: expected dedicated AUTOCLIP_INFINITY folder; refusing Drive access.", file=sys.stderr)
        return 2

    print("DRIVE_ROOT_VERIFIED: dedicated AUTOCLIP_INFINITY folder is configured.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
